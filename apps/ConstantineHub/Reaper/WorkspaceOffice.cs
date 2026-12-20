using ConstantineHub.Reaper;

namespace ConstantineHub;

internal sealed partial class MainForm
{
    private OfficePage? _office;
    private Button? _hideReaper, _disconnectReaper;

    internal void AddOfficeCard(FlowLayoutPanel dashboard)
    {
        try
        {
            _office = new OfficePage(this, UpdateOfficeShortcuts);
            dashboard.Controls.Add(_office);
        }
        catch (Exception ex)
        {
            Log("Reaper Office unavailable: " + ex.GetType().Name);
        }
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
        _disconnectReaper.Visible = _office?.Session.Demo == true || _office?.Checking == true;
    }

    internal void HideBody() => _office?.Dismiss();
    internal void StopOffice() => _office?.Disconnect();

    protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
    {
        if (keyData == (Keys.Control | Keys.Shift | Keys.F12) &&
            (_office?.Session.Demo == true || _office?.Checking == true))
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
        using var icon = UiPass.LoadAsset("file_transfer_3.png");
        if (icon == null) b.Text = "Files";
        else
        {
            var side = 26 * DeviceDpi / 96;
            b.Image = new Bitmap(icon, side, side);
            b.Disposed += (_, _) => b.Image?.Dispose();
        }
        b.Click += async (_, _) => await OpenFileInboxAsync();
        _tunnelActionTips.SetToolTip(b, b.AccessibleName);
        return b;
    }
}
