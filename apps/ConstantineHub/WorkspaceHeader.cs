namespace ConstantineHub;

internal sealed partial class MainForm
{
    internal void AttachWorkspaceHeader()
    {
        int S(int value) => (int)Math.Round(value * Math.Max(1f, DeviceDpi / 96f));
        var shell = Controls.OfType<TableLayoutPanel>().First(p => p.ColumnCount == 3);
        var navigation = (ScrollableControl)shell.GetControlFromPosition(0, 0)!;
        var nav = HelperDescendants<TableLayoutPanel>(navigation).First(p => p.RowCount >= 8 && p.ColumnCount == 1);
        var top = shell.GetControlFromPosition(1, 0)!;
        var home = HelperDescendants<Button>(navigation).First(b => b.Text == "Home");
        var homeHost = HelperDescendants<Panel>(top).First(p => p.Name == "TopNavigationHost");
        home.Parent!.Controls.Remove(home);
        homeHost.Controls.Add(home); home.Dock = DockStyle.Left; home.Width = S(95); home.Margin = Padding.Empty;
        AttachOfficeNavigation(homeHost, home);
        nav.RowStyles[2].Height = 0;

        // Reuse the real selector and actions, so project switching keeps its existing validation.
        var project = HelperDescendants<TableLayoutPanel>(shell).First(p => p.Name == "GodotProjectSelector");
        var oldParent = project.Parent!;
        var caption = project.Controls.OfType<Label>().First(l => l.Text == "GODOT PROJECT");
        var picker = _projectPicker!;
        var actions = project.Controls.OfType<FlowLayoutPanel>().Single();
        var hint = project.Controls.OfType<Label>().First(l => !ReferenceEquals(l, caption));
        project.Controls.Remove(caption); project.Controls.Remove(picker); project.Controls.Remove(actions);
        project.Controls.Remove(hint); hint.Dispose();
        project.ColumnCount = 3; project.RowCount = 1; project.ColumnStyles.Clear(); project.RowStyles.Clear();
        project.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, S(128)));
        project.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        project.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, S(238)));
        project.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        project.Padding = new Padding(0, S(4), 0, S(4));
        project.Controls.Add(caption, 0, 0); project.Controls.Add(picker, 1, 0); project.Controls.Add(actions, 2, 0);
        caption.Font = new Font("Segoe UI Semibold", 9F);
        caption.TextAlign = ContentAlignment.MiddleLeft;
        picker.Anchor = AnchorStyles.Left | AnchorStyles.Right; picker.Dock = DockStyle.None;
        actions.Dock = DockStyle.Fill; actions.Padding = Padding.Empty;
        oldParent.Controls.Remove(project);
        var topLayout = top.Controls.OfType<TableLayoutPanel>().First();
        topLayout.RowCount = 2; topLayout.RowStyles.Clear();
        topLayout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        topLayout.RowStyles.Add(new RowStyle(SizeType.Absolute, S(46)));
        topLayout.Controls.Add(project, 0, 1); topLayout.SetColumnSpan(project, 3);
        project.Dock = DockStyle.Fill; project.Margin = Padding.Empty;
    }
}

internal sealed class ConHubBrand : Control
{
    internal static readonly Color ConColor = ColorTranslator.FromHtml("#FC6064");
    internal static readonly Color HubColor = ColorTranslator.FromHtml("#BFFCA4");
    internal ConHubBrand()
    {
        DoubleBuffered = true; AccessibleName = "ConHub."; AccessibleRole = AccessibleRole.StaticText;
        Font = new Font("Segoe UI Semibold", 24F); ForeColor = HubColor;
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        const TextFormatFlags flags = TextFormatFlags.NoPadding | TextFormatFlags.SingleLine | TextFormatFlags.NoPrefix;
        var con = TextRenderer.MeasureText(e.Graphics, "Con", Font, Size.Empty, flags);
        var hub = TextRenderer.MeasureText(e.Graphics, "Hub.", Font, Size.Empty, flags);
        var x = Math.Max(0, (ClientSize.Width - con.Width - hub.Width) / 2);
        var y = Math.Max(0, (ClientSize.Height - Math.Max(con.Height, hub.Height)) / 2);
        TextRenderer.DrawText(e.Graphics, "Con", Font, new Point(x, y), ConColor, flags);
        TextRenderer.DrawText(e.Graphics, "Hub.", Font, new Point(x + con.Width, y), HubColor, flags);
    }
}
