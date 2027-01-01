// A small window for tests/real_pc.py to work in. Save writes what is in the box to the file given.
using System;
using System.IO;
using System.Windows.Forms;

static class Target {
    [STAThread]
    static void Main(string[] args) {
        var form = new Form { Text = "Prontus Test", Width = 460, Height = 260, TopMost = true, StartPosition = FormStartPosition.CenterScreen };
        var name = new TextBox { Left = 120, Top = 30, Width = 260, AccessibleName = "Name" };
        var secret = new TextBox { Left = 120, Top = 70, Width = 260, AccessibleName = "Password", UseSystemPasswordChar = true };
        var save = new Button { Left = 120, Top = 120, Width = 100, Text = "Save" };
        save.Click += (s, e) => File.WriteAllText(args[0], name.Text);
        form.Controls.AddRange(new Control[] { name, secret, save });
        form.Shown += (s, e) => form.Activate();
        Application.Run(form);
    }
}
