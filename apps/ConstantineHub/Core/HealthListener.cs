using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;

namespace ConstantineHub.Core;

internal static class HealthListener
{
    // Do not mistake an unresponsive or incompatible tunnel for a non-tunnel.
    // Only skip the HTTP probe for identified, unrelated listeners.
    internal static string? KnownConflict(int port)
    {
        if (Owner(port, includeWildcard: true) is not int pid) return null;
        try
        {
            using var process = Process.GetProcessById(pid);
            var name = process.ProcessName;
            return pid == Environment.ProcessId || name.Equals("codex", StringComparison.OrdinalIgnoreCase)
                ? $"{name} (PID {pid})" : null;
        }
        catch (Exception ex) when (ex is ArgumentException or InvalidOperationException or System.ComponentModel.Win32Exception)
        { return null; }
    }

    internal static int ReadPort(string file)
    {
        try
        {
            using var stream = File.OpenRead(file);
            if (stream.Length is 0 or > 100) return 0;
            Span<byte> bytes = stackalloc byte[(int)stream.Length];
            stream.ReadExactly(bytes);
            var url = System.Text.Encoding.ASCII.GetString(bytes).Trim();
            var match = Regex.Match(url, @"^http://127\.0\.0\.1:([0-9]{1,5})/?$");
            return ushort.TryParse(match.Groups[1].Value, out var port) ? port : 0;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { return 0; }
    }

    [DllImport("iphlpapi.dll")]
    private static extern uint GetExtendedTcpTable([Out] byte[]? table, ref int size,
        bool order, int family, int tableClass, int reserved);

    internal static int? Owner(int port, bool includeWildcard = false)
    {
        // IPv4 TCP_TABLE_OWNER_PID_LISTENER. Each MIB_TCPROW_OWNER_PID has six DWORDs.
        const int ipv4 = 2, listeners = 3, rowSize = 24;
        int size = 0;
        byte[]? table = null;
        for (var attempt = 0; attempt < 3; attempt++)
        {
            var result = GetExtendedTcpTable(table, ref size, false, ipv4, listeners, 0);
            if (result == 122 && size is >= 4 and <= 16_777_216)
            {
                table = new byte[size];
                continue;
            }
            if (result != 0 || table is null) return null;
            var count = BitConverter.ToInt32(table, 0);
            if (count > (table.Length - 4) / rowSize) return null;
            int? owner = null;
            for (var i = 0; i < count; i++)
            {
                var offset = 4 + i * rowSize;
                var address = BitConverter.ToUInt32(table, offset + 4);
                if ((address != 0x0100007f && !(includeWildcard && address == 0)) ||
                    System.Buffers.Binary.BinaryPrimitives.ReadUInt16BigEndian(table.AsSpan(offset + 8)) != port)
                    continue;
                if (owner.HasValue) return null;
                owner = BitConverter.ToInt32(table, offset + 20);
            }
            return owner;
        }
        return null;
    }
}
