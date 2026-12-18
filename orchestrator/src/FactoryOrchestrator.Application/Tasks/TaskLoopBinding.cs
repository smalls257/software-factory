using System.Text;
using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Application.Tasks;

/// <summary>
/// A task is created already bound to the Loop it will run. A ref that is not an exact
/// version, or params that are not a JSON object, are refused here rather than discovered
/// when the scheduler first tries to start the run.
/// </summary>
public static class TaskLoopBinding
{
    public static UnitResult<CreateTaskFailure> Validate(string? loopRef, string? loopParamsJson) =>
        ValidateRef(loopRef).Bind(() => ValidateParams(loopParamsJson));

    private static UnitResult<CreateTaskFailure> ValidateRef(string? loopRef) =>
        !string.IsNullOrWhiteSpace(loopRef) && ExactLoopRef.TryParse(loopRef, out _)
            ? UnitResult.Success<CreateTaskFailure>()
            : Refuse(CreateTaskFailureKind.InvalidLoopRef, $"loopRef '{loopRef}' is not an exact name@version");

    private static UnitResult<CreateTaskFailure> ValidateParams(string? loopParamsJson)
    {
        if (loopParamsJson is null)
            return UnitResult.Success<CreateTaskFailure>();
        return IsJsonObject(loopParamsJson)
            ? UnitResult.Success<CreateTaskFailure>()
            : Refuse(CreateTaskFailureKind.InvalidLoopParams, "loopParams must be a JSON object");
    }

    // A shape check, not a parse: the reader walks the whole text so malformed JSON is refused,
    // but no value is read -- the Loop's params stay opaque text until the run binds them.
    private static bool IsJsonObject(string json)
    {
        try
        {
            var reader = new Utf8JsonReader(Encoding.UTF8.GetBytes(json));
            if (!reader.Read() || reader.TokenType != JsonTokenType.StartObject)
                return false;
            while (reader.Read()) { }
            return true;
        }
        catch (JsonException)
        {
            return false;
        }
    }

    private static UnitResult<CreateTaskFailure> Refuse(CreateTaskFailureKind kind, string detail) =>
        UnitResult.Failure(new CreateTaskFailure(kind, detail));
}
