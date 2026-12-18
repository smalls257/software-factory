namespace FactoryOrchestrator.Api.Security;

/// <summary>Settings for <see cref="LocalCallerIdentity"/>; comma-separated so compose can set them as env vars.</summary>
public sealed class IdentityOptions
{
    public const string Section = "Identity";

    /// <summary>Peers allowed to act as the operator. Loopback only unless the deployment widens it.</summary>
    public string OperatorNetworks { get; set; } = "127.0.0.0/8,::1/128";

    /// <summary>Browser origins Studio is served from. A foreign origin never becomes the operator.</summary>
    public string AllowedOrigins { get; set; } =
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3001,http://127.0.0.1:3001";
}
