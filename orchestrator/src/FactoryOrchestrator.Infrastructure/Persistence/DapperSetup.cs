using Dapper;
using FactoryOrchestrator.Core.Models;
using System.Data;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public static class DapperSetup
{
    public static void Configure()
    {
        DefaultTypeMap.MatchNamesWithUnderscores = true;
        SqlMapper.AddTypeHandler(new DateTimeOffsetHandler());
        SqlMapper.AddTypeHandler(new PhaseNameTypeHandler());
    }
}

internal sealed class DateTimeOffsetHandler : SqlMapper.TypeHandler<DateTimeOffset>
{
    public override void SetValue(IDbDataParameter parameter, DateTimeOffset value)
    {
        parameter.Value = value;
    }

    public override DateTimeOffset Parse(object value) =>
        value switch
        {
            DateTime dt => new DateTimeOffset(dt),
            DateTimeOffset dto => dto,
            _ => throw new InvalidOperationException($"Cannot convert {value?.GetType().FullName ?? "null"} to DateTimeOffset")
        };
}

internal sealed class EnumStringHandler<T> : SqlMapper.TypeHandler<T> where T : struct, Enum
{
    public override void SetValue(IDbDataParameter parameter, T value)
    {
        parameter.DbType = DbType.String;
        parameter.Value = value.ToString();
    }

    public override T Parse(object value) => Enum.Parse<T>((string)value);
}

// PhaseName has no empty/None sentinel (it's a non-nullable readonly record
// struct), so a DB-level null at this site is a schema contract violation, not
// an absent value. Nullable columns must be handled at the caller with PhaseName?.
file sealed class PhaseNameTypeHandler : SqlMapper.TypeHandler<PhaseName>
{
    public override void SetValue(IDbDataParameter parameter, PhaseName value)
    {
        parameter.Value = value.Value;
        parameter.DbType = DbType.String;
    }

    public override PhaseName Parse(object value) =>
        value is DBNull or null
            ? throw new InvalidOperationException("PhaseName column returned null; non-null phase_name expected here")
            : new PhaseName((string)value);
}
