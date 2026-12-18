namespace CaughtOnDash.Worker.Services
{
    /// <summary>
    /// Whether the analyzer can run the video risk model on this host, and if
    /// not, why (shown to the worker's owner).
    /// </summary>
    public record RiskCheck(bool Available, string Reason);

    /// <summary>
    /// Decides whether a worker takes jobs given its risk-model check.
    /// </summary>
    /// <remarks>
    /// The worker, not the backend, routes jobs to hosts that can run the risk
    /// model: a host that cannot takes no jobs unless its owner turned
    /// RequireRiskModel off, so a result does not depend on which host ran it.
    /// </remarks>
    public static class RiskGate
    {
        public static bool ShouldTakeJobs(bool requireRiskModel, RiskCheck check)
            => !requireRiskModel || check.Available;
    }
}
