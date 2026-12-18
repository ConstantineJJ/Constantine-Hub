using System.Security.Cryptography;
using System.Text.Json;

namespace ConstantineHub.Updater;

/// <summary>Retire only known package files with matching hashes, using the rollback journal.</summary>
internal static class PackageRetirement
{
    private const string HelperRoot = "adapters/mcp-helper";
    private const string Manifest = HelperRoot + "/package-manifest.json";
    internal sealed record RetiredFile(string Relative, string Target, string Backup);

    // Published 0.5.4 and 0.5.5-0.8.1 assets only. Preserve custom replacements.
    private static readonly (string Path, string Hash)[] LegacyArtwork =
    [
        ("Assets/JensenAnimation/Jensen_Connected.png", "98ba0b00b3f01a7076a335c871862423c8efab27721728655451457f7a59aa16"),
        ("Assets/JensenAnimation/Jensen_Disconnected.png", "c8f80e977a24fe45765c040264767cca3ad3c6134d39d7a6319aad9eeb57180e"),
        ("Assets/JensenAnimation/Jensen_Dollar.png", "c3f8f56db74f3fa8ac00c166e9f0015edbb69fedb247e39c74e4af9e79a644c2"),
        ("Jensen_DollarEye.png", "c3f8f56db74f3fa8ac00c166e9f0015edbb69fedb247e39c74e4af9e79a644c2"),
        ("Assets/JensenAnimation/Jensen_RaysBurst.png", "eae71678df1dff29089c4433b20a76896bac097f921464a77bfbb546f2817b78"),
        ("Assets/JensenAnimation/Jensen_RaysRing.png", "378667098f4434e4ab9997036180ca22b3e8c9dd746bca00a7bc81246fd3b58c"),
        ("Assets/JensenAnimation/Jensen_Sparkle.png", "c6a0b4a39a566fb5e4b20af5b9d717766eb7e65744d0839892ee91606538843e"),
        ("Jensen_Sparkle.png", "c6a0b4a39a566fb5e4b20af5b9d717766eb7e65744d0839892ee91606538843e"),
        ("Jensen with rays.png", "2194e7ba0b154824fac2f5516a306c710ca90dff030a7c70cfd854c1a4fdca6e"),
    ];

    internal static IReadOnlyList<RetiredFile> Plan(string source, string target, string backupRoot)
    {
        var retired = new List<RetiredFile>();
        foreach (var (relative, hash) in LegacyArtwork)
        {
            if (File.Exists(Resolve(source, relative))) continue;
            var path = Resolve(target, relative);
            if (!File.Exists(path)) continue;
            using var stream = File.OpenRead(path);
            if (Convert.ToHexStringLower(SHA256.HashData(stream)) == hash)
                retired.Add(new(relative.Replace('/', Path.DirectorySeparatorChar), path, Resolve(backupRoot, relative)));
        }

        var nextManifest = Resolve(source, Manifest);
        var previousManifest = Resolve(target, Manifest);
        // Releases before Helper was introduced have no package files to retire.
        if (!File.Exists(nextManifest) || !File.Exists(previousManifest)) return retired;
        var next = ReadManifest(nextManifest);
        var previous = ReadManifest(previousManifest);
        foreach (var file in previous.Where(file => !next.ContainsKey(file.Key)))
        {
            var relative = HelperRoot + "/" + file.Key;
            var path = Resolve(target, relative);
            var backup = Resolve(backupRoot, relative);
            if (!File.Exists(path)) continue;
            using var stream = File.OpenRead(path);
            if (!string.Equals(Convert.ToHexStringLower(SHA256.HashData(stream)), file.Value, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Obsolete Helper package file was modified; update left it untouched: " + path);
            retired.Add(new(relative.Replace('/', Path.DirectorySeparatorChar), path, backup));
        }
        return retired;
    }

    internal static void Retire(RetiredFile file, IList<string> replaced, TimeSpan timeout)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(file.Backup)!);
        File.Copy(file.Target, file.Backup, overwrite: true);
        UpdateFiles.Retry(() => File.Delete(file.Target), file.Target, timeout);
        // A successfully retired file uses the same restoration journal as a replacement.
        replaced.Add(file.Relative);
    }

    private static Dictionary<string, string> ReadManifest(string path)
    {
        if (new FileInfo(path).Length > 2 * 1024 * 1024)
            throw new InvalidDataException("Helper package manifest is too large.");
        using var document = JsonDocument.Parse(File.ReadAllText(path));
        var manifest = document.RootElement;
        if (manifest.GetProperty("kind").GetString() != "mcp-helper-package" ||
            manifest.GetProperty("schemaVersion").GetInt32() != 1 ||
            manifest.GetProperty("entrypoint").GetString() != "McpHelper.exe")
            throw new InvalidDataException("Unsupported Helper package manifest.");
        var files = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var file in manifest.GetProperty("files").EnumerateObject())
        {
            ValidateRelative(file.Name);
            var hash = file.Value.GetString();
            if (files.Count >= 1500 || hash is null || hash.Length != 64 || !hash.All(char.IsAsciiHexDigit) ||
                !files.TryAdd(file.Name, hash))
                throw new InvalidDataException("Invalid Helper package manifest file entry.");
        }
        if (!files.ContainsKey("McpHelper.exe"))
            throw new InvalidDataException("Helper package manifest has no entrypoint.");
        return files;
    }

    internal static string Resolve(string root, string relative)
    {
        ValidateRelative(relative.Replace(Path.DirectorySeparatorChar, '/'));
        var normalizedRoot = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root));
        var full = Path.GetFullPath(Path.Combine(normalizedRoot, relative));
        if (!full.StartsWith(normalizedRoot + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Update package path escaped its directory.");
        for (var current = full; !string.IsNullOrEmpty(current); current = Path.GetDirectoryName(current))
        {
            try
            {
                if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Update package paths must not contain links or junctions: " + current);
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
        return full;
    }

    private static void ValidateRelative(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || path.Length > 1024 || Path.IsPathRooted(path) ||
            path.Contains('\\') || path.Contains(':') || path.Split('/').Any(segment =>
                segment is "" or "." or ".." || segment.EndsWith('.') || segment.EndsWith(' ') ||
                segment.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0))
            throw new InvalidDataException("Invalid relative Helper package path.");
    }
}
