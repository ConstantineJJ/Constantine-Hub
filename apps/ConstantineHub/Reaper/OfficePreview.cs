namespace ConstantineHub.Reaper;

// An explicit, local view of the same page. No tray, bridge adapters or updater.
internal sealed class OfficePreview : Form
{
    internal OfficePage Page { get; }

    internal OfficePreview()
    {
        Text = "ConHub.   /   Reaper   ·   DEMO";
        Icon = Core.AppIconProvider.Current;
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.None;
        int S(int n) => n * DeviceDpi / 96;
        MinimumSize = new Size(S(560), S(460));
        ClientSize = new Size(S(820), S(630));
        Page = new OfficePage(this, () => { });
        Controls.Add(Page);
    }

    protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
    {
        if (keyData == Keys.Escape) { Page.Dismiss(); return true; }
        if (keyData == (Keys.Control | Keys.Shift | Keys.F12)) { Page.Disconnect(); return true; }
        return base.ProcessCmdKey(ref msg, keyData);
    }
}
