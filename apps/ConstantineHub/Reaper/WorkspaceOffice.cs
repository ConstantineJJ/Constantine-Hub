using ConstantineHub.Reaper;

namespace ConstantineHub;

internal sealed partial class MainForm
{
    private OfficePage? _office;
    private FlowLayoutPanel? _dashboard;
    private TableLayoutPanel? _workspace;
    private Button? _hideReaper, _disconnectReaper, _homeTab, _officeTab;

    internal void RegisterDashboard(TableLayoutPanel shell, FlowLayoutPanel dashboard)
    {
        _workspace = shell;
        _dashboard = dashboard;
    }

    internal void SetOfficeShortcuts(Button hide, Button disconnect)
    {
        _hideReaper = hide;
        _disconnectReaper = disconnect;
        UpdateOfficeShortcuts();
    }

    private void UpdateOfficeShortcuts()
    {
        if (_hideReaper is null || _disconnectReaper is null) return;
        _hideReaper.Visible = _office?.Session.Showing == true;
        var demo = _office?.Session.Demo == true;
        _disconnectReaper.Visible = demo;
        if (_officeTab != null) _officeTab.Text = demo ? "Reaper · DEMO" : "Reaper";
    }

    private void AttachOfficeNavigation(Panel host, Button home)
    {
        _homeTab = home;
        _officeTab = new Button
        {
            Name = "ReaperTab", Dock = DockStyle.Left, Width = 136 * DeviceDpi / 96, Text = "Reaper",
            ForeColor = Color.FromArgb(207, 183, 255), Font = home.Font, Cursor = Cursors.Hand,
            BackColor = host.BackColor, FlatStyle = FlatStyle.Flat, Margin = Padding.Empty
        };
        _officeTab.FlatAppearance.BorderSize = 0;
        _officeTab.Click += (_, _) => ShowOffice();
        host.Controls.Add(_officeTab);
        _officeTab.BringToFront();
    }

    private void ShowOffice()
    {
        if (_workspace == null || _dashboard == null) return;
        try
        {
            if (_office == null)
            {
                var page = new OfficePage(this, UpdateOfficeShortcuts);
                var center = new Panel { Dock = DockStyle.Fill, Margin = Padding.Empty };
                _workspace.SuspendLayout();
                try
                {
                    _workspace.Controls.Remove(_dashboard);
                    _workspace.Controls.Add(center, 1, 1);
                    center.Controls.Add(_dashboard);
                    center.Controls.Add(page);
                    _office = page;
                }
                finally { _workspace.ResumeLayout(true); }
            }
            _dashboard.Visible = false;
            _office.Visible = true;
            _office.BringToFront();
            _officeTab!.BackColor = Color.FromArgb(65, 50, 93);
            _homeTab!.BackColor = _homeTab.Parent!.BackColor;
        }
        catch (Exception ex)
        {
            ShowHubDashboard();
            Log("Reaper Office unavailable: " + ex.GetType().Name);
        }
    }

    internal void ShowHubDashboard()
    {
        if (_office != null) _office.Visible = false;
        if (_dashboard != null) _dashboard.Visible = true;
        if (_homeTab != null) _homeTab.BackColor = Color.FromArgb(38, 44, 49);
        if (_officeTab != null) _officeTab.BackColor = _officeTab.Parent!.BackColor;
    }

    internal void HideBody() => _office?.Dismiss();
    internal void StopOffice() => _office?.Disconnect();

    protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
    {
        if (keyData == (Keys.Control | Keys.Shift | Keys.F12) && _office?.Session.Demo == true)
        {
            StopOffice();
            return true;
        }
        if (keyData == Keys.Escape && _office?.Session.Showing == true)
        {
            HideBody();
            return true;
        }
        return base.ProcessCmdKey(ref msg, keyData);
    }

    internal Button CreateInboxShortcut()
    {
        var b = new Button
        {
            Name = "OpenFileInbox", AccessibleName = "Files / Файлы", FlatStyle = FlatStyle.Flat,
            BackColor = Color.Transparent, Cursor = Cursors.Hand, Margin = Padding.Empty,
            Size = new Size(36 * DeviceDpi / 96, 36 * DeviceDpi / 96)
        };
        b.FlatAppearance.BorderSize = 0;
        b.FlatAppearance.MouseOverBackColor = Color.FromArgb(50, 62, 76);
        b.Paint += (_, e) =>
        {
            var g = e.Graphics;
            g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            g.ScaleTransform(b.ClientSize.Width / 36f, b.ClientSize.Height / 36f);
            using var pen = new Pen(Color.FromArgb(254, 185, 87), 1.7f);
            g.DrawPolygon(pen, new Point[] {new(6,9),new(14,9),new(17,12),new(30,12),new(30,27),new(6,27)});
            foreach (var p in new[] { new Point(18,16), new(14,22), new(22,22) })
                g.FillPolygon(Brushes.Wheat, new Point[] {new(p.X,p.Y-3),new(p.X+3,p.Y-1),new(p.X+3,p.Y+2),
                    new(p.X,p.Y+4),new(p.X-3,p.Y+2),new(p.X-3,p.Y-1)});
        };
        b.Click += async (_, _) => await OpenFileInboxAsync();
        _tunnelActionTips.SetToolTip(b, b.AccessibleName);
        return b;
    }
}
