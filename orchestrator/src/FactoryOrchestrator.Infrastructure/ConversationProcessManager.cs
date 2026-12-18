using System.Collections.Concurrent;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using YamlDotNet.Serialization;
using YamlDotNet.Serialization.NamingConventions;

namespace FactoryOrchestrator.Infrastructure;

/// <summary>
/// Manages per-(project, role) PI conversation sessions backed by IPiSessionPool.
/// Each user message is forwarded to a pooled PiSession and the assistant reply is delivered
/// to the waiting chat request, or stored as a conversation message when that request gave up.
/// </summary>
public sealed class ConversationProcessManager(
    IOptions<PiConversationOptions> options,
    IProjectRepository projects,
    ITaskRepository tasks,
    IConversationRepository conversationRepo,
    IAgentConfigClient agentConfigClient,
    IMcpConfigGenerator mcpConfig,
    IPiSessionPool pool,
    ILogger<ConversationProcessManager> logger,
    IPendingTurnStore? pendingTurnStore = null) : IConversationProcessManager
{
    private readonly PiConversationOptions _opts = options.Value;

    private record ConversationSession(
        Guid ConversationId,
        string ConfigFingerprint,
        string OrchestratorUrl,
        Func<string, Task>? OnToken,
        string ProjectContext,
        string? ProviderOverride = null,
        string? ModelOverride = null,
        IReadOnlyDictionary<string, string>? ExtraTemplateParams = null);

    private readonly ConcurrentDictionary<(Guid ProjectId, string Role), ConversationSession> _sessions = new();

    private static readonly JsonSerializerOptions _snakeCase = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    private static readonly IDeserializer _yaml = new DeserializerBuilder()
        .WithNamingConvention(UnderscoredNamingConvention.Instance)
        .IgnoreUnmatchedProperties()
        .Build();

    // ── IConversationProcessManager ──────────────────────────────────────────

    public async Task EnsureStartedAsync(
        Guid projectId, string role, Guid conversationId,
        string orchestratorUrl, Func<string, Task>? onToken, CancellationToken ct,
        string? providerOverride = null, string? modelOverride = null,
        IReadOnlyDictionary<string, string>? extraTemplateParams = null)
    {
        var roleConfig = await agentConfigClient.GetRoleConfigAsync(role, ct);
        var fingerprint = ConfigFingerprint(roleConfig) + $"|{providerOverride}|{modelOverride}";
        var key = (projectId, role);

        if (_sessions.TryGetValue(key, out var existing) &&
            existing.ConversationId == conversationId &&
            existing.ConfigFingerprint == fingerprint)
        {
            _sessions[key] = existing with { OnToken = onToken };
            return;
        }

        var projectContext = await BuildProjectContextAsync(projectId, conversationId, ct);
        _sessions[key] = new ConversationSession(
            conversationId, fingerprint, orchestratorUrl, onToken, projectContext,
            providerOverride, modelOverride, extraTemplateParams);
        logger.LogInformation("Session ready for project {ProjectId} role {Role}", projectId, role);
    }

    public async Task SendMessageAsync(
        Guid projectId, string role, string message, CancellationToken ct)
    {
        var key = (projectId, role);
        if (!_sessions.TryGetValue(key, out var session))
            throw new InvalidOperationException($"No session for project {projectId} role {role}");

        var history = await BuildConversationHistoryAsync(session.ConversationId, ct);
        var roleConfig = await agentConfigClient.GetRoleConfigAsync(role, ct);

        // Fire-and-forget: caller observes streaming progress via the onToken callback;
        // RunPiTurnAsync only delivers the assistant reply. Persisting the user message is
        // always the caller's responsibility.
        _ = Task.Run(
            () => RunPiTurnAsync(projectId, role, message, session, history, roleConfig),
            CancellationToken.None);
    }

    // ── PI session turn ──────────────────────────────────────────────────────

    private async Task RunPiTurnAsync(
        Guid projectId, string role, string message,
        ConversationSession session, string history, AgentRoleConfig? roleConfig)
    {
        try
        {
            var systemPrompt = RenderSystemPrompt(role, session.ProjectContext, history, session.ExtraTemplateParams);
            var useDocker = _opts.RoleDockerImages.ContainsKey(role);
            var mcpJson = BuildMcpJson(role, session.OrchestratorUrl, useDocker);
            // Caller override wins; otherwise the role config supplies the agent-shell provider/model.
            // Without this resolution pi spawns with its baked-in default ("gemma") and the local
            // LLM rejects every turn, leaving the orchestrator timing out on log_response.
            var provider = session.ProviderOverride ?? AgentProviderResolver.ResolvePiProvider(roleConfig);
            var model = session.ModelOverride ?? AgentProviderResolver.ResolvePiModel(roleConfig);
            if (useDocker && roleConfig?.Provider is null)
                throw new InvalidOperationException($"the {role} role has no model provider bound to it");
            var request = new PiLaunchRequest(
                projectId, role, systemPrompt, mcpJson, session.OrchestratorUrl,
                provider, model, roleConfig, session.ConversationId);

            var piSession = await pool.GetOrCreateAsync(projectId, role, request, CancellationToken.None);

            var finalMessage = await piSession.SendAsync(message, session.OnToken, CancellationToken.None);
            var reply = DescribeReply(finalMessage);
            await DeliverReplyAsync(session.ConversationId, reply);
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "PI turn failed for project {ProjectId} role {Role}", projectId, role);
            // Deliver the failure so the UI can show an error state rather than a silent gap.
            var failure = $"[Turn failed: {ex.Message}]";
            await DeliverReplyAsync(session.ConversationId, failure);
        }
    }

    // The chat request gives up long before a slow agent does. Its late answer still belongs in the
    // conversation, or the user sees their own message with nothing after it.
    private async Task DeliverReplyAsync(Guid conversationId, string reply)
    {
        if (pendingTurnStore is null || pendingTurnStore.Complete(conversationId, reply, metadata: null)) return;
        if (!pendingTurnStore.TakeAbandoned(conversationId)) return;
        await conversationRepo.AddMessageAsync(
            new ConversationMessage { ConversationId = conversationId, Role = "assistant", Content = reply }, CancellationToken.None);
    }

    // An agent that answered through log_response has already completed its turn, so this text only
    // reaches the user when it finished without calling the tool and without saying anything.
    private static string DescribeReply(string streamedText) =>
        string.IsNullOrWhiteSpace(streamedText) ? "[The agent finished without writing an answer.]" : streamedText;

    // ── Helpers ──────────────────────────────────────────────────────────────

    private string RenderSystemPrompt(
        string role, string projectContext, string conversationHistory,
        IReadOnlyDictionary<string, string>? extraParams = null)
    {
        if (!_opts.RoleRecipeFiles.TryGetValue(role, out var fileStem))
            throw new ArgumentException($"Unknown role '{role}'");

        var recipePath = System.IO.Path.Combine(_opts.RecipesDirectory, $"{fileStem}.yaml");
        var raw = System.IO.File.ReadAllText(recipePath);
        var recipe = _yaml.Deserialize<Dictionary<string, object>>(raw);
        var instructions = recipe.TryGetValue("instructions", out var inst) ? inst?.ToString() ?? "" : "";

        return EvaluateTemplate(instructions, projectContext, conversationHistory, extraParams);
    }

    // Evaluates {{ project_context }}, {{ conversation_history }},
    // {% if conversation_history %}...{% else %}...{% endif %} blocks,
    // and any extra recipe-specific parameters (e.g. {{ jira_issue }}, {{ workspace }}).
    private static string EvaluateTemplate(
        string template, string projectContext, string history,
        IReadOnlyDictionary<string, string>? extraParams = null)
    {
        var rendered = template
            .Replace("{{ project_context }}", projectContext)
            .Replace("{{project_context}}", projectContext);

        if (extraParams != null)
            foreach (var (key, value) in extraParams)
            {
                rendered = rendered
                    .Replace($"{{{{ {key} }}}}", value)
                    .Replace($"{{{{{key}}}}}", value);
            }

        // Properly evaluate the if/else block so the else-branch appears on first turn.
        rendered = Regex.Replace(
            rendered,
            @"\{%[-\s]*if conversation_history[-\s]*%\}(.*?)\{%[-\s]*else[-\s]*%\}(.*?)\{%[-\s]*endif[-\s]*%\}",
            m => string.IsNullOrWhiteSpace(history) ? m.Groups[2].Value : m.Groups[1].Value.Replace("{{ conversation_history }}", history).Replace("{{conversation_history}}", history),
            RegexOptions.Singleline);

        return rendered;
    }

    // internal for unit test access
    internal string BuildMcpJson(string role, string orchestratorUrl, bool useDocker) =>
        mcpConfig.BuildForConversation(role, orchestratorUrl, useDocker);

    private static string ConfigFingerprint(AgentRoleConfig? config) =>
        $"{config?.Provider?.Id}|{config?.Provider?.AgentProvider}|{config?.Model}";

    // ── Context builders ─────────────────────────────────────────────────────

    private async Task<string> BuildProjectContextAsync(Guid projectId, Guid conversationId, CancellationToken ct)
    {
        if (projectId == Guid.Empty)
            return "{}";

        var projectMaybe = await projects.GetByIdAsync(projectId, ct);
        if (projectMaybe.HasNoValue)
            throw new KeyNotFoundException($"Project {projectId} not found");
        var project = projectMaybe.Value;

        var allTasks = await tasks.ListAsync(ct: ct);

        var recentTasks = allTasks
            .Where(t => t.ProjectId == projectId)
            .TakeLast(10)
            .Select(t => new { id = t.Id, title = t.Title, status = t.Status.ToString(), repo = t.Repo });

        var context = new
        {
            id = project.Id,
            conversation_id = conversationId,
            name = project.Name,
            description = project.Description,
            repos = project.Repos.Select(r => new
            {
                repo = r.Repo,
                repoUrl = r.RepoUrl,
                techStack = r.TechStack,
                conventions = r.Conventions,
            }),
            goals = project.Goals.Select(g => new
            {
                id = g.Id,
                description = g.Description,
                status = g.Status.ToString(),
            }),
            recent_tasks = recentTasks,
        };

        return JsonSerializer.Serialize(context, _snakeCase);
    }

    private async Task<string> BuildConversationHistoryAsync(Guid conversationId, CancellationToken ct)
    {
        var messages = await conversationRepo.GetMessagesAsync(conversationId, ct);
        // The current user message was persisted before this call, so exclude it —
        // it arrives via stdin as the actual user prompt and would otherwise appear twice.
        var priorMessages = messages.Count > 0 && messages[^1].Role == "user"
            ? messages.Take(messages.Count - 1).ToList()
            : messages;
        if (priorMessages.Count == 0) return string.Empty;
        var lines = priorMessages.Select(m =>
            $"{(m.Role == "user" ? "User" : "Assistant")}: {m.Content}");
        return string.Join("\n\n", lines);
    }
}
