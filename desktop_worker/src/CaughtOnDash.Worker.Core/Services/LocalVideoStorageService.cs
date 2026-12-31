using System;
using System.IO;

namespace CaughtOnDash.Worker.Services
{
    public class LocalVideoStorageService
    {
        private readonly string _workDirectory;

        public LocalVideoStorageService()
        {
            _workDirectory = Path.Combine(Path.GetTempPath(), "caught_on_dash_worker");
            EnsureWorkDirectory();
        }

        public string WorkDirectory => _workDirectory;

        private void EnsureWorkDirectory()
        {
            try
            {
                if (!Directory.Exists(_workDirectory))
                {
                    Directory.CreateDirectory(_workDirectory);
                    Logger.Log($"Created work directory: {_workDirectory}");
                }
            }
            catch (Exception ex)
            {
                Logger.Log($"Failed to create work directory: {ex.Message}", Logger.LogLevel.Error);
            }
        }

        public string GetVideoPath(Guid videoId)
        {
            return Path.Combine(_workDirectory, $"video_{videoId}.mp4");
        }

        /// <summary>Per-job directory the analyzer writes evidence images into.</summary>
        public string GetArtifactDirectory(Guid videoId)
        {
            return Path.Combine(_workDirectory, $"artifacts_{videoId}");
        }

        /// <summary>
        /// Per-job directory for the owner's photos. Separate from the artifact
        /// directory: these are inputs, and nothing in here is uploaded back.
        /// </summary>
        public string GetPhotoDirectory(Guid videoId)
        {
            return Path.Combine(_workDirectory, $"photos_{videoId}");
        }

        /// <summary>
        /// Per-clip directory for making the visitors' copy. Separate from the
        /// job's files: the same clip may be analyzed at the same time.
        /// </summary>
        public string GetCopyDirectory(Guid videoId)
        {
            return Path.Combine(_workDirectory, $"copy_{videoId}");
        }

        /// <summary>Per-clip directory for reading plates, apart from the copy and the job.</summary>
        public string GetPlateDirectory(Guid videoId)
        {
            return Path.Combine(_workDirectory, $"plates_{videoId}");
        }

        public void CleanupDirectory(string directory)
        {
            try
            {
                if (Directory.Exists(directory))
                {
                    Directory.Delete(directory, recursive: true);
                    Logger.Log($"Cleaned up artifact directory: {directory}");
                }
            }
            catch (Exception ex)
            {
                Logger.Log($"Failed to cleanup artifact directory: {ex.Message}", Logger.LogLevel.Warning);
            }
        }

        public void CleanupVideoFile(string filePath)
        {
            try
            {
                if (File.Exists(filePath))
                {
                    File.Delete(filePath);
                    Logger.Log($"Cleaned up video file: {filePath}");
                }
            }
            catch (Exception ex)
            {
                Logger.Log($"Failed to cleanup video file: {ex.Message}", Logger.LogLevel.Warning);
            }
        }

        public void CleanupAllVideoFiles()
        {
            try
            {
                if (Directory.Exists(_workDirectory))
                {
                    var files = Directory.GetFiles(_workDirectory, "video_*.mp4");
                    foreach (var file in files)
                    {
                        File.Delete(file);
                    }
                    Logger.Log($"Cleaned up {files.Length} video files");
                }
            }
            catch (Exception ex)
            {
                Logger.Log($"Failed to cleanup video files: {ex.Message}", Logger.LogLevel.Warning);
            }
        }
    }
}
