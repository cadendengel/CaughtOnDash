using System;
using System.Collections.Generic;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace CaughtOnDash.Worker.Models
{
    public class WorkerConfig
    {
        public string WorkerId { get; set; } = "caden-desktop-1";
        public string WorkerName { get; set; } = "Caden Desktop";
        public string BackendUrl { get; set; } = "";
        public string ApiToken { get; set; } = "";

        /// <summary>"python" for real analysis, "placeholder" for the stub.</summary>
        /// <remarks>
        /// Defaults to the placeholder so a worker without a Python environment
        /// still runs. Switching is a config change, not a rebuild.
        /// </remarks>
        public string Analyzer { get; set; } = "placeholder";

        /// <summary>Interpreter to run the analyzer with -- point this at the venv.</summary>
        public string PythonExecutable { get; set; } = "python";

        /// <summary>Path to analyze.py, absolute or relative to the worker binary.</summary>
        public string AnalyzerScriptPath { get; set; } = "";

        public int AnalyzerTimeoutSeconds { get; set; } = 900;

        /// <summary>
        /// Take no jobs when the Python analyzer reports that it cannot run the
        /// video risk model on this host (for example no CUDA).
        /// </summary>
        /// <remarks>
        /// On by default so a result does not depend on which host ran it. Set
        /// it to false to keep a Mac or CPU host analyzing without the risk
        /// score. Configs saved before this key existed load as true.
        /// </remarks>
        public bool RequireRiskModel { get; set; } = true;

        /// <summary>
        /// Interpreter that finds faces and plates for the visitors' copy: a venv
        /// of its own with requirements-blur.txt. Needed once the backend asks
        /// for the areas to blur; see analyzer/README.md.
        /// </summary>
        public string BlurPython { get; set; } = "";

        /// <summary>Folder with the two models of blur_areas.py.</summary>
        public string BlurModels { get; set; } = "";

        /// <summary>Folder with CUDA 13's libraries; empty when they are on PATH.</summary>
        public string BlurCudaLibraries { get; set; } = "";

        public bool IsConfigured => !string.IsNullOrWhiteSpace(BackendUrl) && !string.IsNullOrWhiteSpace(ApiToken);
    }

    // The backend serializes snake_case. Newtonsoft does not bridge snake_case to
    // PascalCase on its own, so every multi-word field needs an explicit name --
    // without it the property silently keeps its default (e.g. Guid.Empty).
    public class WorkerStatus
    {
        [JsonProperty("worker_id")]
        public string WorkerId { get; set; } = "";

        [JsonProperty("status")]
        public string Status { get; set; } = "offline";

        [JsonProperty("last_seen_at")]
        public DateTime? LastSeenAt { get; set; }

        [JsonProperty("current_job_id")]
        public string? CurrentJobId { get; set; }
    }

    public class JobDto
    {
        [JsonProperty("job_id")]
        public Guid JobId { get; set; }

        [JsonProperty("video_id")]
        public Guid VideoId { get; set; }

        [JsonProperty("title")]
        public string Title { get; set; } = "";

        [JsonProperty("description")]
        public string Description { get; set; } = "";

        [JsonProperty("video_url")]
        public string VideoUrl { get; set; } = "";

        [JsonProperty("created_at")]
        public DateTime CreatedAt { get; set; }

        [JsonProperty("analysis_status")]
        public string AnalysisStatus { get; set; } = "pending";

        /// <summary>
        /// Photos the owner attached to the incident report, for the analyzer
        /// to read text from. Signed, short-lived URLs; empty for most videos.
        /// </summary>
        [JsonProperty("photos")]
        public List<JobPhoto> Photos { get; set; } = new();
    }

    public class JobPhoto
    {
        [JsonProperty("artifact_id")]
        public string ArtifactId { get; set; } = "";

        [JsonProperty("url")]
        public string Url { get; set; } = "";

        /// <summary>Fingerprint taken at upload; the download must match it.</summary>
        [JsonProperty("sha256")]
        public string Sha256 { get; set; } = "";

        [JsonProperty("content_type")]
        public string ContentType { get; set; } = "";
    }

    /// <summary>A row in the review or run queue.</summary>
    /// <remarks>
    /// Carries the context needed to decide whether to spend compute on a
    /// video: how long it is, whether it has been analyzed before, and what
    /// the last attempt concluded.
    /// </remarks>
    public class QueueEntry
    {
        [JsonProperty("video_id")]
        public Guid VideoId { get; set; }

        [JsonProperty("title")]
        public string Title { get; set; } = "";

        [JsonProperty("description")]
        public string Description { get; set; } = "";

        [JsonProperty("video_url")]
        public string VideoUrl { get; set; } = "";

        [JsonProperty("thumbnail_url")]
        public string ThumbnailUrl { get; set; } = "";

        [JsonProperty("duration_seconds")]
        public int DurationSeconds { get; set; }

        [JsonProperty("owner_clerk_user_id")]
        public string OwnerClerkUserId { get; set; } = "";

        [JsonProperty("created_at")]
        public DateTime CreatedAt { get; set; }

        [JsonProperty("approval_status")]
        public string ApprovalStatus { get; set; } = "";

        [JsonProperty("analysis_status")]
        public string AnalysisStatus { get; set; } = "";

        [JsonProperty("analysis_priority")]
        public int AnalysisPriority { get; set; }

        [JsonProperty("analysis_stage")]
        public string AnalysisStage { get; set; } = "";

        [JsonProperty("analysis_progress")]
        public int AnalysisProgress { get; set; }

        [JsonProperty("attempt_number")]
        public int AttemptNumber { get; set; } = 1;

        [JsonProperty("previous_attempts")]
        public int PreviousAttempts { get; set; }

        [JsonProperty("last_result")]
        public QueueEntryLastResult? LastResult { get; set; }

        /// <summary>Duration as m:ss, or a dash when it is not known yet.</summary>
        public string DurationDisplay =>
            DurationSeconds > 0
                ? $"{DurationSeconds / 60}:{DurationSeconds % 60:00}"
                : "--";

        /// <summary>"1st run" / "3rd run", so a returning video stands out.
        ///
        /// Said "review" until the approve/reject vocabulary was dropped, where
        /// it was the last survivor of the word and meant something else again:
        /// an analysis attempt, not a human decision.</summary>
        public string AttemptDisplay => PreviousAttempts == 0
            ? "1st run"
            : $"{Ordinal(AttemptNumber)} run";

        /// <summary>What the previous run concluded, for the row's detail line.</summary>
        public string HistoryDisplay
        {
            get
            {
                if (LastResult == null)
                {
                    return "Never analyzed";
                }

                if (LastResult.Status == "failed")
                {
                    return $"Attempt {LastResult.AttemptNumber} failed: {Truncate(LastResult.Error, 60)}";
                }

                return $"Attempt {LastResult.AttemptNumber}: {Truncate(LastResult.Summary, 80)}";
            }
        }

        private static string Ordinal(int value) => value switch
        {
            1 => "1st",
            2 => "2nd",
            3 => "3rd",
            _ => $"{value}th",
        };

        private static string Truncate(string text, int max) =>
            string.IsNullOrEmpty(text) ? "" :
            text.Length <= max ? text : text[..max].TrimEnd() + "...";
    }

    public class QueueEntryLastResult
    {
        [JsonProperty("attempt_number")]
        public int AttemptNumber { get; set; }

        [JsonProperty("status")]
        public string Status { get; set; } = "";

        [JsonProperty("summary")]
        public string Summary { get; set; } = "";

        [JsonProperty("tags")]
        public List<string> Tags { get; set; } = new();

        [JsonProperty("error")]
        public string Error { get; set; } = "";
    }

    public class AnalysisResult
    {
        public string Summary { get; set; } = "";
        public List<string> Tags { get; set; } = new();
        public List<AnalysisEvent> Events { get; set; } = new();
        public Dictionary<string, object> Metadata { get; set; } = new();

        /// <summary>
        /// Private evidence (file provenance). Never merged into Metadata:
        /// metadata is published with the video, and this can carry GPS.
        /// </summary>
        public Dictionary<string, object> PrivateData { get; set; } = new();

        /// <summary>Evidence images the analyzer wrote into its output directory.</summary>
        public List<AnalysisArtifact> Artifacts { get; set; } = new();
    }

    public class AnalysisArtifact
    {
        [JsonProperty("path")]
        public string Path { get; set; } = "";

        [JsonProperty("kind")]
        public string Kind { get; set; } = "";

        [JsonProperty("t_seconds")]
        public double? TSeconds { get; set; }

        [JsonProperty("label")]
        public string Label { get; set; } = "";

        [JsonProperty("width")]
        public int Width { get; set; }

        [JsonProperty("height")]
        public int Height { get; set; }

        /// <summary>[x, y, w, h] in the video's pixels, for a crop; null otherwise.</summary>
        [JsonProperty("bbox")]
        public List<int>? Bbox { get; set; }

        /// <summary>For a crop of an owner's photo, the photo it was cut from.</summary>
        [JsonProperty("source_artifact_id")]
        public string? SourceArtifactId { get; set; }
    }

    public class AnalysisEvent
    {
        [JsonProperty("timestamp_seconds")]
        public float TimestampSeconds { get; set; }

        [JsonProperty("label")]
        public string Label { get; set; } = "";

        [JsonProperty("description")]
        public string Description { get; set; } = "";

        [JsonProperty("confidence")]
        public float Confidence { get; set; }
    }

    public class WorkerHeartbeat
    {
        public string WorkerId { get; set; } = "";
        public string WorkerName { get; set; } = "";
        public string Status { get; set; } = "idle";
        public string? CurrentJobId { get; set; }
        public string Stage { get; set; } = "";
        public int Progress { get; set; }
    }

    /// <summary>A clip whose copy for visitors this worker is to make.</summary>
    public class CopyJob
    {
        [JsonProperty("video_id")]
        public Guid VideoId { get; set; }

        [JsonProperty("video_url")]
        public string VideoUrl { get; set; } = "";

        /// <summary>The largest copy the backend accepts.</summary>
        [JsonProperty("max_bytes")]
        public long MaxBytes { get; set; } = 50 * 1024 * 1024;

        /// <summary>Which parts to make silent. Null from a backend that does not say: find the voices.</summary>
        [JsonProperty("voices")]
        public CopyVoices? Voices { get; set; }

        /// <summary>
        /// The areas to blur, as blur_areas.py writes them. Null with an
        /// AreasVersion means that this worker is to find them.
        /// </summary>
        [JsonProperty("areas")]
        public JObject? Areas { get; set; }

        /// <summary>Goes back with the copy. Null when the backend asks for no blur.</summary>
        [JsonProperty("areas_version")]
        public long? AreasVersion { get; set; }
    }

    public class CopyVoices
    {
        /// <summary>[start, end] in seconds for each part; null when the voices are to be found.</summary>
        [JsonProperty("mute")]
        public List<double[]>? Mute { get; set; }
    }

    /// <summary>The line visitor_copy.py prints when it made a copy.</summary>
    public class CopyResult
    {
        /// <summary>[start, end] in seconds for each part that is silent in the copy.</summary>
        [JsonProperty("muted")]
        public List<double[]>? Muted { get; set; }
    }

    public class CopyClaim
    {
        [JsonProperty("copy")]
        public CopyJob? Copy { get; set; }
    }

    /// <summary>A clip whose owner asked for its plates to be read.</summary>
    public class PlateJob
    {
        [JsonProperty("video_id")]
        public Guid VideoId { get; set; }

        /// <summary>Goes back with the result: the backend takes one only for the claim it gave out last.</summary>
        [JsonProperty("claim_id")]
        public string ClaimId { get; set; } = "";

        [JsonProperty("video_url")]
        public string VideoUrl { get; set; } = "";
    }

    public class PlateClaim
    {
        [JsonProperty("reading")]
        public PlateJob? Reading { get; set; }
    }
}
