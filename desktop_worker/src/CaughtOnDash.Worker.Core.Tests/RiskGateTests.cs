using CaughtOnDash.Worker.Models;
using CaughtOnDash.Worker.Services;
using Newtonsoft.Json;
using Xunit;

namespace CaughtOnDash.Worker.Core.Tests
{
    /// <summary>
    /// A host that cannot run the video risk model takes no jobs unless its
    /// owner turned RequireRiskModel off.
    /// </summary>
    public class RiskGateTests
    {
        [Theory]
        [InlineData(true, true, true)]
        [InlineData(true, false, false)]
        [InlineData(false, true, true)]
        [InlineData(false, false, true)]
        public void ShouldTakeJobs(bool requireRiskModel, bool available, bool expected)
        {
            var check = new RiskCheck(available, available ? "available" : "CUDA not available");

            Assert.Equal(expected, RiskGate.ShouldTakeJobs(requireRiskModel, check));
        }

        [Fact]
        public void PlaceholderAnalyzerReportsTheModelAvailable()
        {
            var check = new PlaceholderAnalyzer().CheckRiskModelAsync().GetAwaiter().GetResult();

            Assert.True(check.Available);
            Assert.Equal("placeholder analyzer", check.Reason);
            Assert.True(RiskGate.ShouldTakeJobs(true, check));
        }
    }

    /// <summary>
    /// How the output of analyze.py --risk-check maps to a RiskCheck, without
    /// spawning a process. A wrong answer here idles every worker.
    /// </summary>
    public class RiskCheckParseTests
    {
        [Fact]
        public void ExitZeroIsAvailable()
        {
            var check = PythonAnalyzer.ParseRiskCheck(0, "available\n", "");

            Assert.True(check.Available);
        }

        [Fact]
        public void UnavailableLineGivesTheReason()
        {
            var check = PythonAnalyzer.ParseRiskCheck(1, "unavailable: CUDA not available\r\n", "some log line\n");

            Assert.False(check.Available);
            Assert.Equal("CUDA not available", check.Reason);
        }

        [Fact]
        public void EmptyOutputIsRiskCheckFailed()
        {
            var check = PythonAnalyzer.ParseRiskCheck(1, "", "");

            Assert.False(check.Available);
            Assert.Equal("risk check failed", check.Reason);
        }

        [Fact]
        public void NullOutputIsRiskCheckFailed()
        {
            var check = PythonAnalyzer.ParseRiskCheck(1, null, null);

            Assert.False(check.Available);
            Assert.Equal("risk check failed", check.Reason);
        }

        [Fact]
        public void OlderAnalyzerWithoutTheFlagGivesTheLastStderrLine()
        {
            var stderr = "usage: analyze.py [-h] video_path\n" +
                         "analyze.py: error: unrecognized arguments: --risk-check\n";

            var check = PythonAnalyzer.ParseRiskCheck(2, "", stderr);

            Assert.False(check.Available);
            Assert.Equal("analyze.py: error: unrecognized arguments: --risk-check", check.Reason);
        }

        [Fact]
        public void EmptyReasonAfterThePrefixFallsBackToStderr()
        {
            var check = PythonAnalyzer.ParseRiskCheck(1, "unavailable: \n", "torch not installed\n");

            Assert.False(check.Available);
            Assert.Equal("torch not installed", check.Reason);
        }
    }

    /// <summary>Configs saved before RequireRiskModel existed still require the model.</summary>
    public class WorkerConfigRequireRiskModelTests
    {
        [Fact]
        public void MissingKeyLoadsAsTrue()
        {
            var config = JsonConvert.DeserializeObject<WorkerConfig>(
                "{\"Analyzer\":\"python\",\"AnalyzerTimeoutSeconds\":900}");

            Assert.NotNull(config);
            Assert.True(config!.RequireRiskModel);
        }

        [Fact]
        public void ExplicitFalseIsKept()
        {
            var config = JsonConvert.DeserializeObject<WorkerConfig>(
                "{\"Analyzer\":\"python\",\"RequireRiskModel\":false}");

            Assert.NotNull(config);
            Assert.False(config!.RequireRiskModel);
        }
    }
}
