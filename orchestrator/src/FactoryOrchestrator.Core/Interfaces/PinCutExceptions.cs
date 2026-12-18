namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// The pin store answered and refused: the loop, an agent or a provider it names cannot be pinned.
/// Retrying the same request cannot change the answer. Derives from KeyNotFoundException so the
/// submit path, which already maps that to "pin unresolved", keeps doing so.
/// </summary>
public class PinUnresolvedException(string detail) : KeyNotFoundException(detail);

/// <summary>
/// The pin store answered 404: no such loop version exists. Kept apart from a refused closure
/// (422) so a submitter can say "no such loop" only when that is true.
/// </summary>
public sealed class PinLoopNotFoundException(string detail) : PinUnresolvedException(detail);

/// <summary>
/// The loop ref is not 'name@version'. The submitter's mistake, so it is a 400 that says so,
/// never the empty 500 an unhandled ArgumentException became.
/// </summary>
public sealed class InvalidLoopRefException(string detail) : ArgumentException(detail);

/// <summary>
/// The pin store could not be asked or failed while answering (5xx, timeout, connection failure).
/// The same request may succeed later.
/// </summary>
public sealed class PinStoreUnavailableException(string detail, Exception? inner = null) : Exception(detail, inner);
