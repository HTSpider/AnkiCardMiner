// Anki Card Miner.exe: the one thing to double-click.
// The first time, it sets everything up (Python, the packages, shortcuts) in a small window, then opens the app.
// After that it opens the app straight away. "Anki Card Miner.exe --thor-hub" opens Thor Hub instead.
// Built by launcher\build.cmd with the C# compiler that comes with Windows (C# 5, .NET Framework 4).
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

static class Launcher
{
    public static string Root;
    public static string PythonW { get { return Path.Combine(Root, @".venv\Scripts\pythonw.exe"); } }
    public static string Python { get { return Path.Combine(Root, @".venv\Scripts\python.exe"); } }
    public static string Marker { get { return Path.Combine(Root, @".venv\anki-card-miner-ready.txt"); } }

    [STAThread]
    static void Main(string[] args)
    {
        Root = Path.GetDirectoryName(Application.ExecutablePath);
        bool thorHub = args.Length > 0 && args[0].ToLowerInvariant().Contains("thor");
        if (!File.Exists(Path.Combine(Root, @"miner\app.py")))
        {
            MessageBox.Show("Keep Anki Card Miner.exe in the Anki Card Miner folder, next to the miner folder.",
                "Anki Card Miner", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        if (Ready())
        {
            Open(thorHub);
            return;
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupWindow(thorHub));
    }

    // Set up already, for these exact packages? (A new requirements.txt sets up again.)
    public static bool Ready()
    {
        return File.Exists(PythonW) && File.Exists(Marker) && File.ReadAllText(Marker).Trim() == RequirementsHash();
    }

    public static string RequirementsHash()
    {
        string path = Path.Combine(Root, "requirements.txt");
        if (!File.Exists(path)) return "none";
        using (SHA1 sha = SHA1.Create())
            return BitConverter.ToString(sha.ComputeHash(File.ReadAllBytes(path))).Replace("-", "");
    }

    public static void Open(bool thorHub)
    {
        ProcessStartInfo start = new ProcessStartInfo(PythonW,
            "\"" + Path.Combine(Root, thorHub ? @"miner\thor_hub.py" : @"miner\app.py") + "\"");
        start.WorkingDirectory = Root;
        start.UseShellExecute = false;
        Process.Start(start);
    }
}

class SetupWindow : Form
{
    readonly bool thorHub;
    readonly Label heading = new Label();
    readonly Label step = new Label();
    readonly ProgressBar bar = new ProgressBar();
    readonly TextBox log = new TextBox();
    readonly Button button = new Button();
    bool finished;

    static readonly Color BackShade = Color.FromArgb(16, 18, 23);
    static readonly Color PanelShade = Color.FromArgb(22, 24, 30);
    static readonly Color TextShade = Color.FromArgb(238, 240, 243);
    static readonly Color DimShade = Color.FromArgb(146, 152, 163);
    static readonly Color AccentShade = Color.FromArgb(91, 140, 255);

    public SetupWindow(bool thorHub)
    {
        this.thorHub = thorHub;
        Text = "Setting up Anki Card Miner";
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        ClientSize = new Size(620, 400);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = BackShade;
        ForeColor = TextShade;
        Font = new Font("Segoe UI", 9.75f);

        heading.Text = "Setting up Anki Card Miner";
        heading.Font = new Font("Segoe UI Semibold", 15f);
        heading.SetBounds(28, 22, 560, 34);
        step.Text = "This happens once. It takes a few minutes and needs the internet.";
        step.ForeColor = DimShade;
        step.SetBounds(30, 58, 560, 22);
        bar.SetBounds(30, 92, 560, 6);
        bar.Style = ProgressBarStyle.Continuous;
        bar.Maximum = 6;

        log.Multiline = true;
        log.ReadOnly = true;
        log.ScrollBars = ScrollBars.Vertical;
        log.BorderStyle = BorderStyle.None;
        log.BackColor = PanelShade;
        log.ForeColor = DimShade;
        log.Font = new Font("Consolas", 8.5f);
        log.SetBounds(30, 116, 560, 210);

        button.Text = "Cancel";
        button.FlatStyle = FlatStyle.Flat;
        button.FlatAppearance.BorderColor = Color.FromArgb(50, 54, 62);
        button.BackColor = PanelShade;
        button.ForeColor = TextShade;
        button.SetBounds(450, 346, 140, 34);
        button.Click += delegate
        {
            if (finished) { Launcher.Open(thorHub); Close(); }
            else Close();
        };

        Controls.AddRange(new Control[] { heading, step, bar, log, button });
        Shown += delegate { new Thread(Run) { IsBackground = true }.Start(); };
    }

    [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        int dark = 1;
        try { DwmSetWindowAttribute(Handle, 20, ref dark, 4); } catch { }  // a dark title bar, like the app
    }

    // ---- talking to the window from the setup thread ----
    void Say(string text) { Ui(delegate { step.Text = text; step.ForeColor = TextShade; Log("== " + text); }); }
    void Log(string line) { Ui(delegate { log.AppendText(line + Environment.NewLine); }); }
    void Step(int n) { Ui(delegate { bar.Value = Math.Min(n, bar.Maximum); }); }
    void Ui(MethodInvoker action)
    {
        if (IsDisposed) return;
        if (InvokeRequired) { try { BeginInvoke(action); } catch (InvalidOperationException) { } }
        else action();
    }
    bool Ask(string question)
    {
        DialogResult answer = DialogResult.No;
        Invoke((MethodInvoker)delegate
        {
            answer = MessageBox.Show(this, question, "Anki Card Miner", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
        });
        return answer == DialogResult.Yes;
    }

    int RunCommand(string file, string arguments)
    {
        Log("> " + Path.GetFileName(file) + " " + arguments);
        ProcessStartInfo start = new ProcessStartInfo(file, arguments);
        start.WorkingDirectory = Launcher.Root;
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.RedirectStandardOutput = true;
        start.RedirectStandardError = true;
        start.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        try
        {
            using (Process p = Process.Start(start))
            {
                p.OutputDataReceived += (s, e) => { if (e.Data != null) Log(e.Data); };
                p.ErrorDataReceived += (s, e) => { if (e.Data != null) Log(e.Data); };
                p.BeginOutputReadLine();
                p.BeginErrorReadLine();
                p.WaitForExit();
                return p.ExitCode;
            }
        }
        catch (Exception e)
        {
            Log(e.Message);
            return -1;
        }
    }

    // ---- the setup ----
    void Run()
    {
        try
        {
            Say("Looking for Python…");
            Step(1);
            string[] py = FindPython();
            if (py == null)
            {
                if (!Ask("Anki Card Miner needs Python 3.13, which isn't on this PC.\n\nInstall it now with winget (free, from python.org)?"))
                {
                    Fail("Python 3.13 is needed. Install it from python.org, then open Anki Card Miner.exe again.");
                    return;
                }
                Say("Installing Python 3.13…");
                RunCommand("winget", "install -e --id Python.Python.3.13 --accept-source-agreements --accept-package-agreements");
                py = FindPython();
                if (py == null) { Fail("Python didn't install. Install Python 3.13 from python.org, then open this again."); return; }
            }

            Step(2);
            if (!File.Exists(Launcher.Python))
            {
                Say("Making a private Python for the app (.venv)…");
                if (RunCommand(py[0], py[1] + "-m venv .venv") != 0) { Fail("Couldn't make the .venv folder."); return; }
            }

            Step(3);
            if (RunCommand(Launcher.Python, "-c \"import torch\"") != 0)
            {
                Say("Downloading PyTorch, for reading book pages (the biggest part)…");
                if (RunCommand(Launcher.Python, "-m pip install --disable-pip-version-check torch --index-url https://download.pytorch.org/whl/cpu") != 0)
                { Fail("Couldn't download PyTorch. Check the internet connection and try again."); return; }
            }

            Step(4);
            Say("Installing the rest of the packages…");
            if (RunCommand(Launcher.Python, "-m pip install --disable-pip-version-check -r requirements.txt") != 0)
            { Fail("Couldn't install the packages. Check the internet connection and try again."); return; }

            Step(5);
            Say("Making Start menu and desktop shortcuts…");
            RunCommand(Launcher.Python, "\"" + Path.Combine(Launcher.Root, @"miner\tools\make_shortcuts.py") + "\"");

            if (!OnPath("ffmpeg.exe") && Ask("ffmpeg cuts the scenes, GIFs and voice clips for cards, and it isn't on this PC.\n\nInstall it now with winget?"))
            {
                Say("Installing ffmpeg…");
                RunCommand("winget", "install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements");
            }

            File.WriteAllText(Launcher.Marker, Launcher.RequirementsHash());
            Step(6);
            Done();
        }
        catch (Exception e)
        {
            Log(e.ToString());
            Fail("Something went wrong: " + e.Message);
        }
    }

    // Returns { program, arguments before the script } for Python 3.13 (or 3.12), or null.
    string[] FindPython()
    {
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        foreach (string version in new[] { "3.13", "3.12" })
        {
            foreach (string pyLauncher in new[] { "py", Path.Combine(local, @"Programs\Python\Launcher\py.exe"), @"C:\Windows\py.exe" })
                if (Quiet(pyLauncher, "-" + version + " -c \"print(1)\"")) return new[] { pyLauncher, "-" + version + " " };
            string direct = Path.Combine(local, @"Programs\Python\Python" + version.Replace(".", "") + @"\python.exe");
            if (File.Exists(direct)) return new[] { direct, "" };
        }
        return null;
    }

    static bool Quiet(string file, string arguments)
    {
        try
        {
            ProcessStartInfo start = new ProcessStartInfo(file, arguments);
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardOutput = true;
            start.RedirectStandardError = true;
            using (Process p = Process.Start(start))
            {
                p.StandardOutput.ReadToEnd();
                p.WaitForExit(20000);
                return p.HasExited && p.ExitCode == 0;
            }
        }
        catch { return false; }
    }

    static bool OnPath(string file)
    {
        foreach (string folder in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
        {
            try { if (folder.Length > 0 && File.Exists(Path.Combine(folder.Trim(), file))) return true; }
            catch (ArgumentException) { }
        }
        return false;
    }

    void Done()
    {
        Ui(delegate
        {
            finished = true;
            heading.Text = "All set";
            step.Text = "Next time, Anki Card Miner.exe (or the Start menu) opens the app straight away. "
                      + "Cards are added through Anki with the AnkiConnect add-on, so keep Anki open.";
            step.ForeColor = DimShade;
            step.SetBounds(30, 58, 560, 40);
            button.Text = thorHub ? "Open Thor Hub" : "Open Anki Card Miner";
            button.BackColor = AccentShade;
            button.FlatAppearance.BorderColor = AccentShade;
            button.SetBounds(390, 346, 200, 34);
            AcceptButton = button;
            button.Focus();
        });
    }

    void Fail(string message)
    {
        Ui(delegate
        {
            heading.Text = "Setup stopped";
            step.Text = message;
            step.ForeColor = Color.FromArgb(255, 107, 107);
            button.Text = "Close";
        });
    }
}
