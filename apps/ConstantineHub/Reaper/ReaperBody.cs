using System.ComponentModel;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

namespace ConstantineHub.Reaper;

internal static class Portrait
{
    // Installed Hub: <root>/dist/ConHub. Preview: <root>/Reaper/Office-preview.
    private static string[] Roots()
    {
        var root = Environment.GetEnvironmentVariable("CONSTANTINE_REAPER_HOME");
        var app = AppContext.BaseDirectory;
        return string.IsNullOrWhiteSpace(root)
            ? [Path.Combine(app, "Reaper"), Path.Combine(app, "..", "Reaper"), Path.Combine(app, "..", "..", "Reaper")]
            : [root];
    }

    // Delivery GIFs have a matte. Only play them inside the card.
    internal sealed class ClipImage(Image image, MemoryStream stream) : IDisposable
    {
        internal Image Image => image;
        public void Dispose()
        {
            image.Dispose();
            stream.Dispose();
        }
    }

    internal static ClipImage? Clip(bool question)
    {
        foreach (var dir in Roots())
        {
            try
            {
                if (!Path.IsPathFullyQualified(dir) || new Uri(Path.GetFullPath(dir)).IsUnc) continue;
                var file = Path.Combine(dir, "Delivery_v1", "preview", "gif",
                    question ? "question_dark.gif" : "idle_neutral_dark.gif");
                if (!File.Exists(file) || new FileInfo(file).Length is < 16 or > 3000000) continue;
                using var input = File.OpenRead(file);
                var header = new byte[10];
                input.ReadExactly(header);
                if (!header.AsSpan(0, 6).SequenceEqual("GIF89a"u8) ||
                    BitConverter.ToUInt16(header, 6) != 256 || BitConverter.ToUInt16(header, 8) != 256) continue;
                input.Position = 0;
                // GDI+ decodes later frames lazily. Keep the stream for the whole clip.
                var memory = new MemoryStream();
                Image? source = null;
                try
                {
                    input.CopyTo(memory);
                    memory.Position = 0;
                    source = Image.FromStream(memory);
                    if (source.GetFrameCount(FrameDimension.Time) is >= 2 and <= 160)
                        return new ClipImage(source, memory);
                }
                catch { source?.Dispose(); memory.Dispose(); throw; }
                source?.Dispose();
                memory.Dispose();
            }
            catch (Exception ex) when (ex is IOException or ArgumentException or UnauthorizedAccessException
                or ExternalException or OutOfMemoryException or UriFormatException) { }
        }
        return null;
    }

    internal static Bitmap? Load()
    {
        foreach (var dir in Roots())
        {
            try
            {
                if (!Path.IsPathFullyQualified(dir) || new Uri(Path.GetFullPath(dir)).IsUnc) continue;
                var file = Path.Combine(dir, "Delivery_v1", "preview", "neutral_three_quarter.png");
                if (!File.Exists(file)) continue;
                using var stream = File.OpenRead(file);
                if (stream.Length is < 33 or > 4194304) continue;
                Span<byte> header = stackalloc byte[24];
                stream.ReadExactly(header);
                if (!header[..8].SequenceEqual(new byte[] {137,80,78,71,13,10,26,10}) ||
                    !header[12..16].SequenceEqual("IHDR"u8) ||
                    System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(header[16..]) is 0 or > 1024 ||
                    System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(header[20..]) is 0 or > 1024) continue;
                stream.Position = 0;
                using var image = Image.FromStream(stream, false, true);
                return new Bitmap(image);
            }
            catch (Exception ex) when (ex is IOException or ArgumentException or UnauthorizedAccessException
                or ExternalException or OutOfMemoryException or UriFormatException) { }
        }
        return null;
    }

    internal static void Draw(Graphics g, Image? image, Rectangle area)
    {
        g.SmoothingMode = SmoothingMode.AntiAlias;
        if (image != null)
        {
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.DrawImage(image, area);
            return;
        }
        // Missing delivery is supported. A small hourglass stands in for the portrait.
        var state = g.Save();
        g.TranslateTransform(area.X, area.Y);
        g.ScaleTransform(area.Width / 100f, area.Height / 100f);
        using var fill = new SolidBrush(Color.FromArgb(42, 38, 63));
        using var rim = new Pen(Color.FromArgb(255, 197, 108), 3);
        g.FillEllipse(fill, 10, 10, 80, 80);
        g.DrawPolygon(rim, new Point[] {new(35,29), new(65,29), new(35,71), new(65,71)});
        g.Restore(state);
    }
}

internal sealed class ReaperBody : Form
{
    protected override bool ShowWithoutActivation => true;
    protected override CreateParams CreateParams
    {
        get
        {
            var p = base.CreateParams;
            p.ExStyle |= 0x80000 | 0x20 | 0x08000000 | 0x80; // Layered, transparent, no activate, tool window.
            return p;
        }
    }

    internal ReaperBody()
    {
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        AutoScaleMode = AutoScaleMode.None;
        Text = "Reaper · DEMO";
        TopMost = true;
    }

    internal void Present(Form owner, Image? image)
    {
        var area = Screen.FromControl(owner).WorkingArea;
        int S(int n) => n * owner.DeviceDpi / 96;
        int side = S(184);
        var pos = new Point(area.Right - side - S(24), area.Bottom - side - S(24));
        var size = new Size(side, side);
        using var frame = new Bitmap(side, side, PixelFormat.Format32bppPArgb);
        using (var g = Graphics.FromImage(frame))
        {
            Portrait.Draw(g, image, new Rectangle(0, 0, side, side));
            using var tag = new SolidBrush(Color.FromArgb(239, 42, 35, 63));
            using var font = new Font("Segoe UI", S(11), FontStyle.Bold, GraphicsUnit.Pixel);
            using var center = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center };
            var box = new Rectangle(S(64), S(161), S(56), S(20));
            g.FillRectangle(tag, box);
            g.DrawString("DEMO", font, Brushes.White, box, center);
        }
        Bounds = new Rectangle(pos, size);
        var dc = CreateCompatibleDC(0);
        if (dc == 0) throw new Win32Exception();
        nint bitmap = 0, old = 0;
        try
        {
            bitmap = frame.GetHbitmap(Color.FromArgb(0));
            old = SelectObject(dc, bitmap);
            if (old == 0 || old == -1) throw new Win32Exception();
            var origin = Point.Empty;
            uint blend = 0x01ff0000; // AC_SRC_ALPHA, constant alpha 255
            if (!UpdateLayeredWindow(Handle, 0, ref pos, ref size, dc, ref origin, 0, ref blend, 2))
                throw new Win32Exception();
            Show();
        }
        finally
        {
            if (old != 0 && old != -1) SelectObject(dc, old);
            if (bitmap != 0) DeleteObject(bitmap);
            DeleteDC(dc);
        }
    }

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool UpdateLayeredWindow(nint hwnd, nint dest, ref Point pos, ref Size size,
        nint dc, ref Point source, uint key, ref uint blend, uint flags);
    [DllImport("gdi32.dll")] private static extern nint CreateCompatibleDC(nint dc);
    [DllImport("gdi32.dll")] private static extern nint SelectObject(nint dc, nint obj);
    [DllImport("gdi32.dll")] private static extern bool DeleteObject(nint obj);
    [DllImport("gdi32.dll")] private static extern bool DeleteDC(nint dc);
}
