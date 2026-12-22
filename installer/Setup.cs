// AutoCaption-Setup.exe: unpacks the app into a folder and runs that folder's own setup.cmd --yes hidden, showing what it
// prints. What gets installed, and how, is decided only in autocaption/setup.py. Built by installer/build.py with the
// compiler that comes with Windows, which knows C# 5 and nothing newer.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

namespace AutoCaption
{
    static class Program
    {
        [STAThread]
        static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var screen = Graphics.FromHwnd(IntPtr.Zero)) Look.Scale = screen.DpiX / 96;
            Application.Run(new SetupWindow());
        }
    }

    // --- the look: the light colours of ui/app.css ------------------------------------------------------------------

    static class Look
    {
        public static float Scale = 1;
        public static readonly Color Canvas = Color.FromArgb(0xf4, 0xf5, 0xf7), Surface = Color.White,
            Hover = Color.FromArgb(0xe7, 0xe9, 0xed), Track = Color.FromArgb(0xc9, 0xcd, 0xd4),
            Edge = Color.FromArgb(0x80, 0x86, 0x92), Ink = Color.FromArgb(0x1c, 0x1f, 0x24),
            InkHover = Color.FromArgb(0x3a, 0x3d, 0x42), Muted = Color.FromArgb(0x5f, 0x66, 0x76),
            Blue = Color.FromArgb(0x1e, 0x4f, 0xc2), Danger = Color.FromArgb(0xb3, 0x26, 0x1e);

        public static int Px(int n) { return (int)Math.Round(n * Scale); }

        public static Font Type(string name, float size) { return new Font(name, size * Scale, GraphicsUnit.Pixel); }

        public static void Box(Graphics g, RectangleF r, float radius, Color fill, Color edge, float width)
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.PixelOffsetMode = PixelOffsetMode.Half;
            r.Inflate(-width / 2, -width / 2);
            float d = Math.Min(radius * 2, Math.Min(r.Width, r.Height));
            using (var path = new GraphicsPath())
            using (var brush = new SolidBrush(fill))
            using (var pen = new Pen(edge, width))
            {
                path.AddArc(r.X, r.Y, d, d, 180, 90);
                path.AddArc(r.Right - d, r.Y, d, d, 270, 90);
                path.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
                path.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
                path.CloseFigure();
                g.FillPath(brush, path);
                g.DrawPath(pen, path);
            }
        }
    }

    sealed class FlatButton : Button
    {
        public const int Ring = 3;      // room around the button for the keyboard's focus ring
        readonly bool primary;
        bool hover;

        public FlatButton(string text, bool primary)
        {
            Text = text;
            this.primary = primary;
            Font = Look.Type("Segoe UI Semibold", 13.5f);
            Cursor = Cursors.Hand;
        }

        protected override void OnMouseEnter(EventArgs e) { hover = true; base.OnMouseEnter(e); }
        protected override void OnMouseLeave(EventArgs e) { hover = false; base.OnMouseLeave(e); }

        protected override void OnPaint(PaintEventArgs e)
        {
            e.Graphics.Clear(Look.Canvas);
            var r = new RectangleF(0, 0, Width, Height);
            if (Focused && ShowFocusCues) Look.Box(e.Graphics, r, Look.Px(9), Look.Canvas, Look.Blue, Look.Px(2));
            r.Inflate(-Look.Px(Ring), -Look.Px(Ring));
            Look.Box(e.Graphics, r, Look.Px(7), primary ? hover ? Look.InkHover : Look.Ink : hover ? Look.Hover : Look.Surface,
                     primary ? hover ? Look.InkHover : Look.Ink : Look.Edge, Look.Px(1));
            TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, primary ? Look.Canvas : Look.Ink,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
        }
    }

    /// <summary>A text box with the app's rounded edge.</summary>
    sealed class Field : Panel
    {
        public readonly TextBox Box = new TextBox();

        public Field(string name, Font font)
        {
            DoubleBuffered = true;
            Box.AccessibleName = name;
            Box.BorderStyle = BorderStyle.None;
            Box.BackColor = Look.Surface;
            Box.ForeColor = Look.Ink;
            Box.Font = font;
            Box.GotFocus += delegate { Invalidate(); };
            Box.LostFocus += delegate { Invalidate(); };
            Click += delegate { Box.Focus(); };
            Controls.Add(Box);
        }

        protected override void OnLayout(LayoutEventArgs e)
        {
            int side = Look.Px(10), h = Box.Multiline ? Height - 2 * side : Box.Height;
            Box.SetBounds(side, (Height - h) / 2, Width - (Box.Multiline ? side + Look.Px(4) : 2 * side), h);
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Look.Box(e.Graphics, new RectangleF(0, 0, Width, Height), Look.Px(7), Look.Surface,
                     Box.Focused ? Look.Ink : Look.Edge, Look.Px(Box.Focused ? 2 : 1));
        }
    }

    sealed class Bar : Control
    {
        float value;

        public Bar() { DoubleBuffered = true; AccessibleRole = AccessibleRole.ProgressBar; }

        public float Value { set { if (this.value != value) { this.value = value; Invalidate(); } } }

        protected override void OnPaint(PaintEventArgs e)
        {
            Look.Box(e.Graphics, new RectangleF(0, 0, Width, Height), Height / 2f, Look.Track, Look.Track, 1);
            if (value > 0)
                Look.Box(e.Graphics, new RectangleF(0, 0, Math.Max(Height, Width * value), Height), Height / 2f, Look.Ink, Look.Ink, 1);
        }
    }

    // --- what setup prints ------------------------------------------------------------------------------------------

    /// <summary>The lines a console would show: \r starts the line again (download progress), "cursor up" goes back to an
    /// earlier one, and the other escape codes are left out.</summary>
    sealed class Lines
    {
        public readonly List<string> All = new List<string> { "" };
        public int Changed;         // the first line that is different since this was last set
        int row;
        bool again;
        string escape;              // the code being read, which may arrive in two pieces

        public void Add(string text, Action<string> whole)
        {
            foreach (char c in text)
            {
                if (escape != null)
                {
                    escape += c;
                    if (escape == "[" || c < '@') continue;
                    int n;
                    if (c == 'A') row = Math.Max(0, row - (int.TryParse(escape.Trim('[', 'A'), out n) ? n : 1));
                    escape = null;
                }
                else if (c == '\x1b') escape = "";
                else if (c == '\r') again = true;
                else if (c == '\n')
                {
                    again = false;
                    whole(All[row]);
                    if (++row == All.Count) All.Add("");
                    Changed = Math.Min(Changed, row);
                }
                else if (c >= ' ' || c == '\t')
                {
                    All[row] = again ? c.ToString() : All[row] + c;
                    again = false;
                    Changed = Math.Min(Changed, row);
                }
            }
        }
    }

    /// <summary>A program and everything it starts: they are stopped together, also when this one is killed.</summary>
    sealed class Tree
    {
        readonly Process process;
        readonly IntPtr job;
        readonly Thread reader;
        readonly StringBuilder text = new StringBuilder();

        public Tree(ProcessStartInfo how)
        {
            process = Process.Start(how);
            try
            {
                job = CreateJobObject(IntPtr.Zero, null);
                var limits = new byte[144];     // JOBOBJECT_EXTENDED_LIMIT_INFORMATION on 64-bit Windows
                limits[17] = 0x20;              // its LimitFlags: 0x2000, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                if (!SetInformationJobObject(job, 9, limits, limits.Length) || !AssignProcessToJobObject(job, process.Handle))
                    throw new Win32Exception();
            }
            catch { process.Kill(); throw; }
            reader = new Thread(Read) { IsBackground = true };
            reader.Start();
            process.StandardInput.Close();      // Command() waits for this, so nothing starts outside the job
        }

        void Read()
        {
            var some = new char[4096];
            int n;
            while ((n = process.StandardOutput.Read(some, 0, some.Length)) > 0)
                lock (text) text.Append(some, 0, n);
        }

        public string Take()
        {
            lock (text)
            {
                string s = text.ToString();
                text.Clear();
                return s;
            }
        }

        /// <summary>Its exit code, or null while it runs.</summary>
        public int? Ended()
        {
            if (!process.HasExited) return null;
            reader.Join(1000);
            return process.ExitCode;
        }

        public void Stop()
        {
            TerminateJobObject(job, 1);
            process.WaitForExit(5000);
            CloseHandle(job);
        }

        [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern IntPtr CreateJobObject(IntPtr security, string name);
        [DllImport("kernel32", SetLastError = true)]
        static extern bool SetInformationJobObject(IntPtr job, int kind, byte[] info, int size);
        [DllImport("kernel32", SetLastError = true)]
        static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
        [DllImport("kernel32")]
        static extern bool TerminateJobObject(IntPtr job, uint code);
        [DllImport("kernel32")]
        static extern bool CloseHandle(IntPtr handle);
    }

    // --- the window -------------------------------------------------------------------------------------------------

    class SetupWindow : Form
    {
        // the titles setup.py prints, in its order (tests/test_setup.py compares them)
        internal static readonly string[] Steps = {
            "Getting ready",
            "pywebview (the window)",
            "FFmpeg (reads and writes video)",
            "Models folder",
            "Whisper environment",
            "Speaker environment",
            "Whisper model (large-v3)",
            "Speaker model (pyannote community-1)",
            "Text model for Tidy-up",
            "Denoise model (Kim_Vocal_2)",
            "llama.cpp (runs the text model)",
            "Shortcut",
            "Check",
        };
        const string SpeakerModel = "Speaker model (pyannote community-1)";
        const int Needed = 30, Roomy = 40;      // GB
        const int W = 560, H = 440, Side = 32;

        // the tests give their own
        internal static Func<Stream> AppFiles = () => Assembly.GetExecutingAssembly().GetManifestResourceStream("app.zip");
        internal static string[] LinkFolders = {
            Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            Environment.GetFolderPath(Environment.SpecialFolder.Programs) };

        internal readonly Panel Page1 = new Panel(), Page2 = new Panel();
        internal readonly Field Folder, Token, Log;
        internal readonly FlatButton InstallButton = new FlatButton("Install", true), Main = new FlatButton("", true),
            Second = new FlatButton("Stop", false);
        internal readonly Label Space, Message, Title, About, Ask;
        readonly Bar bar = new Bar();
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 200 };
        readonly Stopwatch clock = new Stopwatch();
        readonly Font body = Look.Type("Segoe UI", 13.5f), strong = Look.Type("Segoe UI Semibold", 13.5f),
            big = Look.Type("Segoe UI Semibold", 21);

        string folder, small = "", last;        // small: the folder they were told is short of space
        internal Tree Running;
        Lines lines;
        int step;
        Dictionary<string, string> reasons;
        List<string> open;
        Action mainAction;

        public SetupWindow()
        {
            Text = "AutoCaption Setup";
            AutoScaleMode = AutoScaleMode.None;     // everything here is measured with Look.Px
            ClientSize = new Size(Look.Px(W), Look.Px(H));
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Look.Canvas;
            ForeColor = Look.Ink;
            Font = body;
            Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
            Page1.Dock = Page2.Dock = DockStyle.Fill;
            Page2.Visible = false;
            Controls.Add(Page1);
            Controls.Add(Page2);

            const int inner = W - 2 * Side, browse = 100;
            Words(Page1, "Install AutoCaption", big, Look.Ink, 24, inner, 32);
            Words(Page1, "It needs an NVIDIA graphics card and about " + Needed + " GB of disk space.", body, Look.Muted, 60, inner, 22);

            Words(Page1, "Folder", strong, Look.Ink, 102, inner, 22);
            Folder = new Field("Folder", body);
            Put(Page1, Folder, Side, 126, inner - browse - 8, 34);
            var pick = new FlatButton("Browse…", false);
            Put(Page1, pick, W - Side - browse, 126, browse, 34);
            Space = Words(Page1, "", body, Look.Muted, 166, inner, 22);

            Words(Page1, "Hugging Face token (optional)", strong, Look.Ink, 210, inner, 22);
            Token = new Field("Hugging Face token, optional", body);
            Token.Box.UseSystemPasswordChar = true;
            Put(Page1, Token, Side, 234, inner, 34);
            Words(Page1, "Without it everything works except telling the speakers apart.", body, Look.Muted, 274, inner, 22);
            var links = new LinkLabel { Font = body, ForeColor = Look.Muted, LinkColor = Look.Blue, ActiveLinkColor = Look.Ink,
                                        VisitedLinkColor = Look.Blue, LinkBehavior = LinkBehavior.HoverUnderline,
                                        Text = "To get one, agree to the model's terms, then make a token of the kind Read." };
            links.Links.Clear();
            Link(links, "agree to the model's terms", "https://huggingface.co/pyannote/speaker-diarization-community-1");
            Link(links, "make a token", "https://huggingface.co/settings/tokens");
            links.LinkClicked += (s, e) => Process.Start((string)e.Link.LinkData);
            Put(Page1, links, Side - 1, 296, inner + 1, 22);

            Message = Words(Page1, "", body, Look.Danger, H - 76, inner - 150, 44);
            Message.TextAlign = ContentAlignment.MiddleLeft;
            Put(Page1, InstallButton, W - Side - 134, H - 71, 134, 34);

            Title = Words(Page2, "", big, Look.Ink, 24, inner, 32);
            About = Words(Page2, "", body, Look.Muted, 60, inner, 22);
            About.AutoEllipsis = true;
            Page2.Controls.Add(bar);
            Log = new Field("What setup prints", Look.Type("Consolas", 12));
            Log.Box.Multiline = Log.Box.ReadOnly = true;
            Log.Box.ScrollBars = ScrollBars.Vertical;
            Log.Box.MaxLength = int.MaxValue;
            Page2.Controls.Add(Log);
            Ask = Words(Page2, "Stop setup? What is done stays, and running Setup again goes on from there.", body, Look.Ink,
                        H - 76, inner - 210, 44);
            Ask.TextAlign = ContentAlignment.MiddleLeft;
            Put(Page2, Second, W - Side - 188, H - 71, 86, 34);
            Page2.Controls.Add(Main);

            Folder.Box.TextChanged += delegate { ShowSpace(); };
            Folder.Box.Text = UsualFolder();
            AcceptButton = InstallButton;
            pick.Click += delegate
            {
                string picked = FolderDialog.Pick(this);
                if (picked != null) Folder.Box.Text = IsApp(picked) ? picked : Path.Combine(picked, "AutoCaption");
            };
            InstallButton.Click += delegate { Install(); };
            Second.Click += delegate { StopAndClose(); };
            Main.Click += delegate { mainAction(); };
            timer.Tick += delegate { Tick(); };
        }

        static void Put(Control page, Control c, int x, int y, int w, int h)
        {
            int ring = c is FlatButton ? FlatButton.Ring : 0;
            c.SetBounds(Look.Px(x - ring), Look.Px(y - ring), Look.Px(w + 2 * ring), Look.Px(h + 2 * ring));
            page.Controls.Add(c);
        }

        static Label Words(Control page, string text, Font font, Color color, int y, int w, int h)
        {
            // Windows' labels start their text 3 pixels in
            var label = new Label { Text = text, Font = font, ForeColor = color, UseMnemonic = false };
            Put(page, label, Side - 3, y, w + 6, h);
            return label;
        }

        static void Link(LinkLabel label, string words, string address)
        {
            label.Links.Add(label.Text.IndexOf(words), words.Length, address);
        }

        // --- page 1: the folder ---

        /// <summary>The app's own folder for settings, which also remembers where Setup put the app.</summary>
        static string Memory()
        {
            return Path.Combine(Environment.GetEnvironmentVariable("AUTOCAPTION_DATA")
                ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "AutoCaption"), "folder.txt");
        }

        static bool Installed(string folder)
        {
            return File.Exists(Path.Combine(folder, "setup.cmd")) && File.Exists(Path.Combine(folder, "autocaption", "setup.py"));
        }

        static bool IsApp(string folder)
        {
            return Path.GetFileName(folder).Equals("AutoCaption", StringComparison.OrdinalIgnoreCase) || Installed(folder);
        }

        /// <summary>Free GB on the folder's drive, or null when it can't be told.</summary>
        static double? Free(string folder)
        {
            try { return new DriveInfo(folder.Substring(0, 1)).AvailableFreeSpace / Math.Pow(2, 30); }
            catch (Exception) { return null; }
        }

        internal static string UsualFolder()
        {
            try
            {
                string before = File.ReadAllText(Memory()).Trim();
                if (Installed(before)) return before;
            }
            catch (Exception) { }       // not there, or not readable: it is only a proposal
            string usual = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "AutoCaption");
            string system = Environment.SystemDirectory.Substring(0, 1);
            if (Free(system) >= Roomy) return usual;
            string roomiest = DriveInfo.GetDrives().Where(d => d.DriveType == DriveType.Fixed && Free(d.Name) != null)
                .OrderByDescending(d => Free(d.Name)).Select(d => d.Name).FirstOrDefault();
            return roomiest == null || roomiest.StartsWith(system) ? usual : roomiest + "AutoCaption";
        }

        void ShowSpace()
        {
            string text = Folder.Box.Text.Trim();
            double? free = Regex.IsMatch(text, @"^[A-Za-z]:") ? Free(text) : null;
            Space.Text = free == null ? "" : string.Format("{0:0} GB free on {1}:", Math.Floor(free.Value), char.ToUpper(text[0]));
            Say("", Look.Danger);
            InstallButton.Text = "Install";
            small = "";
        }

        void Say(string text, Color color)
        {
            Message.ForeColor = color;
            Message.Text = text;
        }

        internal void Install()
        {
            try
            {
                string text = Folder.Box.Text.Trim().Trim('"');
                if (!Regex.IsMatch(text, @"^[A-Za-z]:\\"))
                {
                    Say(@"Type the whole path, for example D:\AutoCaption", Look.Danger);
                    return;
                }
                folder = Path.GetFullPath(text);
                // never among files that aren't the app's: deleting the app means deleting its folder
                if (!IsApp(folder.TrimEnd('\\')) && Directory.Exists(folder) && Directory.EnumerateFileSystemEntries(folder).Any())
                    folder = Path.Combine(folder, "AutoCaption");
                folder = folder.TrimEnd('\\');
                if (folder.Length > 80 || folder.Contains(";"))
                {
                    // inside it are paths of up to 180 letters, and Windows allows 260; Python's search path is split at ";"
                    Say("Pick a folder with a shorter path and no ; in it.", Look.Danger);
                    return;
                }
                if (Directory.Exists(Path.Combine(folder, ".git")))
                {
                    Say("This folder holds AutoCaption's source code. Pick another one.", Look.Danger);
                    return;
                }
                double? free = Free(folder);
                if (free < Needed && !Installed(folder) && small != folder)
                {
                    Folder.Box.Text = folder;
                    small = folder;
                    Say("There may not be enough space on this drive.", Look.Ink);
                    InstallButton.Text = "Install anyway";
                    return;
                }
                using (var files = AppFiles()) Unpack(files, folder);
                Directory.CreateDirectory(Path.GetDirectoryName(Memory()));
                File.WriteAllText(Memory(), folder);
            }
            catch (Exception e)
            {
                Say(e is UnauthorizedAccessException ? "This folder can't be written to. Pick another one." : e.Message, Look.Danger);
                return;
            }
            Page1.Visible = false;
            Page2.Visible = true;
            Run();
        }

        /// <summary>Puts the app's files in the folder, over older ones. Nothing else in it is touched.</summary>
        internal static void Unpack(Stream zip, string folder)
        {
            using (var archive = new ZipArchive(zip))
                foreach (var entry in archive.Entries.Where(e => e.Name != ""))
                {
                    string path = Path.Combine(folder, entry.FullName.Replace('/', '\\'));
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    using (var from = entry.Open())
                    using (var to = File.Create(path))
                        from.CopyTo(to);
                }
        }

        // --- page 2: setup runs ---

        /// <summary>The folder's own setup.cmd, hidden. The folder is only the working directory, never on the command line, so
        /// its name can hold anything. "set /p" waits until the standard input is closed.</summary>
        internal static ProcessStartInfo Command(string folder, string args, string token)
        {
            var how = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"),
                "/d /s /c \"set /p AC=& call .\\setup.cmd " + args + " 2>&1\"")
            {
                WorkingDirectory = folder, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardOutput = true, StandardOutputEncoding = new UTF8Encoding(false),
            };
            how.EnvironmentVariables["AUTOCAPTION_SETUP_TOKEN"] = token;
            how.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            how.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
            how.EnvironmentVariables["TQDM_POSITION"] = "-1";       // Hugging Face shows progress only in a console without it
            return how;
        }

        void Run()
        {
            lines = new Lines();
            reasons = new Dictionary<string, string>();
            open = new List<string>();
            last = "";
            step = 0;
            Log.Box.Clear();
            ActiveControl = null;
            clock.Restart();
            ShowStep();
            Footer(false, null, null);
            try { Running = new Tree(Command(folder, "--yes", Token.Box.Text.Trim())); }
            catch (Exception e)
            {
                last = e.Message;
                Finish(1);
                return;
            }
            SetThreadExecutionState(0x80000001);        // the PC shouldn't fall asleep in the middle of it
            timer.Start();
        }

        void Tick()
        {
            int? code = Running.Ended();                // asked first, so its last words are still read
            lines.Add(Running.Take(), Read);
            if (code != null) lines.Add("\n", Read);
            ShowLog();
            if (code == null) ShowStep();
            else Finish(code.Value);
        }

        /// <summary>One whole line that setup printed.</summary>
        void Read(string line)
        {
            if (line.Trim() != "") last = line.Trim();
            int i = Array.IndexOf(Steps, line);
            if (i > step)
            {
                step = i;
                clock.Restart();
            }
            var said = Regex.Match(line, "^  Not done: (.+)");
            if (said.Success) reasons[Steps[step]] = said.Groups[1].Value;
            said = Regex.Match(line, @"^Still open: (.+?)\. Run setup");
            if (said.Success) open = said.Groups[1].Value.Split(new[] { ", " }, StringSplitOptions.None).ToList();
        }

        void ShowStep()
        {
            Title.Text = Steps[step];
            string time = clock.Elapsed.ToString(clock.Elapsed.TotalHours >= 1 ? @"h\:mm\:ss" : @"m\:ss");
            About.Text = "Step " + (step + 1) + " of " + Steps.Length + ", " + time + " so far";
            bar.Value = (float)step / Steps.Length;
            bar.AccessibleName = "Step " + (step + 1) + " of " + Steps.Length;
        }

        void ShowLog()
        {
            var box = Log.Box;
            // not while they are selecting something in it, to copy
            if (lines.Changed >= lines.All.Count || box.Focused && box.SelectionLength > 0) return;
            int start = lines.All.Take(lines.Changed).Sum(l => l.Length + 2);
            box.Select(start, box.TextLength - start);
            box.SelectedText = string.Join("\r\n", lines.All.Skip(lines.Changed));
            box.ScrollToCaret();
            lines.Changed = int.MaxValue;
        }

        void Finish(int code)
        {
            timer.Stop();
            SetThreadExecutionState(0x80000000);
            if (Running != null) Running.Stop();
            Running = null;
            bool speakersOpen = open.Count == 1 && open[0] == SpeakerModel;
            string link = Path.Combine(folder, "AutoCaption.lnk");
            if (code == 0 || speakersOpen)
            {
                Title.Text = "AutoCaption is ready";
                About.Text = "It is on the desktop and in the Start menu.";
                try
                {
                    foreach (string to in LinkFolders) File.Copy(link, Path.Combine(to, "AutoCaption.lnk"), true);
                }
                catch (Exception) { About.Text = "To open it later, use the AutoCaption shortcut in " + folder + "."; }
                if (speakersOpen)
                    About.Text = (Token.Box.Text.Trim() != "" && reasons.ContainsKey(SpeakerModel) ? reasons[SpeakerModel]
                        : "It doesn't tell the speakers apart yet.") + " To add that, run this Setup again with a Hugging Face token.";
                // through Explorer, which knows the PATH that the installers have just changed
                Footer(false, "Open AutoCaption", delegate
                {
                    Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"), "\"" + link + "\"");
                    Close();
                });
            }
            else
            {
                Title.Text = "Not finished yet";
                About.Text = open.Count == 0 ? last : "Still open:\n" + string.Join("\n",
                    open.Select(o => reasons.ContainsKey(o) ? o + ": " + reasons[o] : o));
                Footer(false, "Try again", Run);
            }
            Arrange();
            Main.Focus();
        }

        /// <summary>The row under the log. ask: the question with Stop. main: the main button's text, or null for none.</summary>
        void Footer(bool ask, string main, Action action)
        {
            Ask.Visible = Second.Visible = ask;
            Main.Visible = main != null;
            Main.Text = main ?? "";
            mainAction = action;
            AcceptButton = main == null ? null : Main;
            Arrange();
        }

        void Arrange()
        {
            const int inner = W - 2 * Side;
            int text = TextRenderer.MeasureText(About.Text, About.Font, new Size(About.Width - Look.Px(6), 0),
                                                TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix).Height;
            About.Height = Math.Min(text + Look.Px(2), Look.Px(150));
            int y = About.Bottom + Look.Px(12);
            bar.Visible = mainAction == null || Running != null;
            if (bar.Visible)
            {
                bar.SetBounds(Look.Px(Side), y, Look.Px(inner), Look.Px(6));
                y = bar.Bottom + Look.Px(16);
            }
            Log.SetBounds(Look.Px(Side), y, Look.Px(inner), Look.Px(Main.Visible ? H - 88 : H - Side) - y);
            Log.Box.ScrollToCaret();
            int w = Ask.Visible ? 86 : 160;
            Put(Page2, Main, W - Side - w, H - 71, w, 34);
        }

        // --- closing ---

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            base.OnFormClosing(e);
            if (Running == null) return;
            if (e.CloseReason != CloseReason.UserClosing)       // Windows shuts down
            {
                Running.Stop();
                return;
            }
            e.Cancel = true;
            Footer(true, "Go on", delegate { Footer(false, null, null); });
            Main.Focus();
        }

        void StopAndClose()
        {
            timer.Stop();
            Running.Stop();
            Running = null;
            Close();
        }

        [DllImport("kernel32")]
        static extern uint SetThreadExecutionState(uint flags);
    }

    // --- Windows' own folder dialog; the one in WinForms is the old tree ----------------------------------------------

    static class FolderDialog
    {
        public static string Pick(IWin32Window owner)
        {
            var dialog = Make();
            if (dialog.Show(owner.Handle) != 0) return null;        // cancelled
            IShellItem item;
            dialog.GetResult(out item);
            string path;
            item.GetDisplayName(0x80058000, out path);              // SIGDN_FILESYSPATH
            return path;
        }

        internal static IFileDialog Make()
        {
            var dialog = (IFileDialog)new FileOpenDialog();
            dialog.SetOptions(0x20 | 0x40);                         // FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM
            return dialog;
        }

        [ComImport, Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")]
        class FileOpenDialog { }

        // the methods that aren't used only keep their place in the order
        [ComImport, Guid("42f85136-db7e-439c-85f1-e4075d135fc8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        internal interface IFileDialog
        {
            [PreserveSig] int Show(IntPtr owner);
            void SetFileTypes();
            void SetFileTypeIndex();
            void GetFileTypeIndex();
            void Advise();
            void Unadvise();
            void SetOptions(uint options);
            void GetOptions(out uint options);
            void SetDefaultFolder();
            void SetFolder(IShellItem folder);
            void GetFolder(out IShellItem folder);
            void GetCurrentSelection();
            void SetFileName();
            void GetFileName();
            void SetTitle();
            void SetOkButtonLabel();
            void SetFileNameLabel();
            void GetResult(out IShellItem item);
        }

        [ComImport, Guid("43826d1e-e718-42ee-bc55-a1e261c37bfe"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        internal interface IShellItem
        {
            void BindToHandler();
            void GetParent();
            void GetDisplayName(uint kind, [MarshalAs(UnmanagedType.LPWStr)] out string name);
        }
    }
}
