// AutoCaption-Setup.exe: unpacks the app into a folder, asks that folder's own setup.cmd what is missing (--check), and
// runs it hidden for what the user ticks (--yes --only=...), showing what it prints. What there is to install, and how, is
// decided only in autocaption/setup.py. Built by installer/build.py with the compiler that comes with Windows, which knows
// C# 5 and nothing newer.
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
using System.Web.Script.Serialization;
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

    /// <summary>One of setup.py's items(), as its --check prints them.</summary>
    sealed class Item
    {
        public string key { get; set; }
        public string title { get; set; }
        public string why { get; set; }
        public double size { get; set; }        // GB
        public string[] needs { get; set; }
        public bool must { get; set; }
        public bool most { get; set; }
        public bool there { get; set; }

        public static string Size(double gb)
        {
            return gb >= 1 ? gb.ToString("0.0") + " GB" : (gb * 1000).ToString("0") + " MB";
        }
    }

    /// <summary>A row of the list: a tick box, what it is and what for, and its size.</summary>
    sealed class Tick : CheckBox
    {
        public readonly Item Item;
        readonly Font strong, body;

        public Tick(Item item, Font strong, Font body)
        {
            Item = item;
            this.strong = strong;
            this.body = body;
            Text = item.title + ", " + Amount() + ": " + item.why;     // for screen readers
            Checked = item.must || item.key == "ffmpeg";        // the big downloads are the user's choice
            Enabled = !item.must;
            Cursor = Cursors.Hand;
        }

        string Amount() { return (Item.most ? "up to " : "") + Item.Size(Item.size); }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            g.Clear(Look.Canvas);
            int side = Look.Px(18), ring = Look.Px(3), top = (Height - side) / 2;
            if (Focused && ShowFocusCues)
                Look.Box(g, new RectangleF(0, top - ring, side + 2 * ring, side + 2 * ring), Look.Px(6), Look.Canvas, Look.Blue, Look.Px(2));
            Color fill = !Checked ? Look.Surface : Enabled ? Look.Ink : Look.Edge;
            Look.Box(g, new RectangleF(ring, top, side, side), Look.Px(4), fill, Checked ? fill : Look.Edge, Look.Px(1));
            if (Checked)
                using (var pen = new Pen(Look.Surface, 2 * Look.Scale))
                    g.DrawLines(pen, new[] { new PointF(ring + side * .24f, top + side * .52f), new PointF(ring + side * .43f, top + side * .70f),
                                             new PointF(ring + side * .77f, top + side * .32f) });
            const TextFormatFlags line = TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix | TextFormatFlags.EndEllipsis;
            int x = side + 2 * ring + Look.Px(6), w = TextRenderer.MeasureText(Item.title, strong).Width,
                size = TextRenderer.MeasureText(Amount(), body).Width;
            TextRenderer.DrawText(g, Item.title, strong, new Rectangle(x, 0, w, Height), Look.Ink, line);
            TextRenderer.DrawText(g, Item.why, body, new Rectangle(x + w, 0, Width - x - w - size, Height), Look.Muted, line);
            // DrawText leaves some room at the end, which would keep it from the edge
            TextRenderer.DrawText(g, Amount(), body, new Rectangle(Width - size, 0, size + Look.Px(4), Height), Look.Ink, line | TextFormatFlags.Right);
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
        // the steps setup.py always ends with (tests/test_setup.py compares the titles)
        static readonly string[] LastSteps = { "Shortcut", "Check" };
        const int Needed = 30, Roomy = 40;      // GB
        const double Unpacked = 1.5;            // on the disk it all takes about this much more than its download
        const int NoPython = 3;                 // setup.cmd --check ends with it
        const int W = 600, Side = 32, Inner = W - 2 * Side;

        // the tests give their own
        internal static Func<string, Stream> Resource = name => Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
        internal static string[] LinkFolders = {
            Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            Environment.GetFolderPath(Environment.SpecialFolder.Programs) };

        internal readonly Panel Page1 = new Panel(), Page2 = new Panel(), ListPage = new Panel();
        internal readonly Field Folder, Token, Log;
        internal readonly FlatButton Main = new FlatButton("", true);
        internal readonly Label Space, Message, Title, About, Ask, Already, Total, ListMessage;
        internal readonly List<Tick> Ticks = new List<Tick>();
        readonly Panel rows = new Panel { AutoScroll = true };
        readonly LinkLabel links;
        internal readonly FlatButton next =new FlatButton("Continue", true), stop = new FlatButton("Stop", false),
            back = new FlatButton("Back", false), download = new FlatButton("Download and install", true);
        readonly Bar bar = new Bar();
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 200 };
        readonly Stopwatch clock = new Stopwatch();
        readonly Font body = Look.Type("Segoe UI", 13.5f), strong = Look.Type("Segoe UI Semibold", 13.5f),
            big = Look.Type("Segoe UI Semibold", 21);

        string folder, models, last;            // models: the folder they go into
        internal Tree Running;
        bool checking;                          // it runs setup.cmd --check
        Lines lines;
        List<string> json;                      // what --check printed
        List<Item> chosen, leftOut;
        List<string> steps;
        int step, high;                         // high: the window's height, as W is its width
        Dictionary<string, string> reasons;
        List<string> open;
        Action mainAction;

        public SetupWindow()
        {
            Text = "AutoCaption Setup";
            AutoScaleMode = AutoScaleMode.None;     // everything here is measured with Look.Px
            high = 280;
            ClientSize = new Size(Look.Px(W), Look.Px(high));
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Look.Canvas;
            ForeColor = Look.Ink;
            Font = body;
            Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
            foreach (var page in new[] { Page1, Page2, ListPage })
            {
                page.Dock = DockStyle.Fill;
                page.Visible = page == Page1;
                Controls.Add(page);
            }

            const int browse = 100;
            Words(Page1, "Install AutoCaption", big, Look.Ink, 24, Inner, 32);
            Words(Page1, "It needs an NVIDIA graphics card and about " + Needed + " GB of disk space.", body, Look.Muted, 60, Inner, 22);
            Words(Page1, "Folder", strong, Look.Ink, 102, Inner, 22);
            Folder = new Field("Folder", body);
            Put(Page1, Folder, Side, 126, Inner - browse - 8, 34);
            var pick = new FlatButton("Browse…", false);
            Put(Page1, pick, W - Side - browse, 126, browse, 34);
            Space = Words(Page1, "", body, Look.Muted, 166, Inner, 22);
            Message = Words(Page1, "", body, Look.Danger, high - 76, Inner - 150, 44);
            Message.TextAlign = ContentAlignment.MiddleLeft;
            Put(Page1, next, W - Side - 134, high - 71, 134, 34);

            Words(ListPage, "Missing on this PC", big, Look.Ink, 24, Inner, 32);
            Already = Words(ListPage, "", body, Look.Muted, 60, Inner, 22);
            ListPage.Controls.Add(rows);
            Total = Words(ListPage, "", strong, Look.Ink, 0, Inner, 22);
            ListMessage = Words(ListPage, "", body, Look.Danger, 0, Inner - 280, 44);
            ListMessage.TextAlign = ContentAlignment.MiddleLeft;
            links = new LinkLabel { Font = body, ForeColor = Look.Muted, LinkColor = Look.Blue, ActiveLinkColor = Look.Ink,
                                    VisitedLinkColor = Look.Blue, LinkBehavior = LinkBehavior.HoverUnderline,
                                    Text = "Agree to its terms, make a Hugging Face token (kind Read) and paste it here:" };
            links.Links.Clear();
            Link(links, "Agree to its terms", "https://huggingface.co/pyannote/speaker-diarization-community-1");
            Link(links, "make a Hugging Face token", "https://huggingface.co/settings/tokens");
            links.LinkClicked += (s, e) => Process.Start((string)e.Link.LinkData);
            Token = new Field("Hugging Face token", body);
            Token.Box.UseSystemPasswordChar = true;
            Token.Box.TextChanged += delegate { ShowTotal(); };
            rows.Controls.Add(links);
            rows.Controls.Add(Token);

            Title = Words(Page2, "", big, Look.Ink, 24, Inner, 32);
            About = Words(Page2, "", body, Look.Muted, 60, Inner, 22);
            About.AutoEllipsis = true;
            Page2.Controls.Add(bar);
            Log = new Field("What setup prints", Look.Type("Consolas", 12));
            Log.Box.Multiline = Log.Box.ReadOnly = true;
            Log.Box.ScrollBars = ScrollBars.Vertical;
            Log.Box.MaxLength = int.MaxValue;
            Page2.Controls.Add(Log);
            Ask = Words(Page2, "Stop setup? What is done stays, and running Setup again goes on from there.", body, Look.Ink,
                        0, Inner - 210, 44);
            Ask.TextAlign = ContentAlignment.MiddleLeft;
            Page2.Controls.Add(stop);
            Page2.Controls.Add(Main);

            Folder.Box.TextChanged += delegate { ShowSpace(); };
            Folder.Box.Text = UsualFolder();
            AcceptButton = next;
            pick.Click += delegate
            {
                string picked = FolderDialog.Pick(this);
                if (picked != null) Folder.Box.Text = IsApp(picked) ? picked : Path.Combine(picked, "AutoCaption");
            };
            next.Click += delegate { Unpack(); };
            back.Click += delegate { Show(Page1, 280, next); };
            download.Click += delegate { Download(); };
            stop.Click += delegate { StopAndClose(); };
            Main.Click += delegate { mainAction(); };
            timer.Tick += delegate { Poll(); };
        }

        void Show(Panel page, int height, IButtonControl enter)
        {
            foreach (var p in new[] { Page1, Page2, ListPage }) p.Visible = p == page;
            var screen = Screen.FromControl(this).WorkingArea;
            int frame = Height - ClientSize.Height, before = Height;
            high = Math.Min(height, (int)((screen.Height - frame) / Look.Scale));
            ClientSize = new Size(Look.Px(W), Look.Px(high));
            Top = Math.Max(screen.Top, Top - (Height - before) / 2);        // it grows from its middle
            AcceptButton = enter;
            ActiveControl = null;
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
        internal static Func<string, double?> Free = folder =>
        {
            try { return new DriveInfo(folder.Substring(0, 1)).AvailableFreeSpace / Math.Pow(2, 30); }
            catch (Exception) { return null; }
        };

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
            Message.Text = "";
        }

        /// <summary>Puts the app into the folder, so its own setup.cmd can say what is missing.</summary>
        internal void Unpack()
        {
            try
            {
                string text = Folder.Box.Text.Trim().Trim('"');
                if (!Regex.IsMatch(text, @"^[A-Za-z]:\\"))
                {
                    Message.Text = @"Type the whole path, for example D:\AutoCaption";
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
                    Message.Text = "Pick a folder with a shorter path and no ; in it.";
                    return;
                }
                if (Directory.Exists(Path.Combine(folder, ".git")))
                {
                    Message.Text = "This folder holds AutoCaption's source code. Pick another one.";
                    return;
                }
                using (var files = Resource("app.zip")) Unpack(files, folder);
                Directory.CreateDirectory(Path.GetDirectoryName(Memory()));
                File.WriteAllText(Memory(), folder);
            }
            catch (Exception e)
            {
                Message.Text = e is UnauthorizedAccessException ? "This folder can't be written to. Pick another one." : e.Message;
                return;
            }
            Folder.Box.Text = folder;
            CheckPC();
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

        // --- the list: what is missing ---

        /// <summary>What can be found without Python, where setup.py can't look: the same checks as there.</summary>
        internal static Func<string, bool> There = key =>
        {
            if (key == "webview2")
            {
                const string id = @"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}";
                return new[] { @"HKEY_LOCAL_MACHINE\SOFTWARE\WOW6432Node\", @"HKEY_LOCAL_MACHINE\SOFTWARE\", @"HKEY_CURRENT_USER\Software\" }
                    .Select(root => Microsoft.Win32.Registry.GetValue(root + id, "pv", null) as string)
                    .Any(version => !string.IsNullOrEmpty(version) && version != "0.0.0.0");
            }
            return key == "ffmpeg" && new[] { "ffmpeg.exe", "ffprobe.exe" }.All(exe =>
                (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';').Any(d => File.Exists(d.Trim().Trim('"').TrimEnd('\\') + "\\" + exe)));
        };

        void CheckPC()
        {
            Show(Page2, 280, null);
            checking = true;
            steps = null;
            json = new List<string>();
            Title.Text = "Checking this PC";
            About.Text = "Looking for what is already there.";
            Start("--check", "");
        }

        void Checked(int code)
        {
            checking = false;
            if (code != 0 && code != NoPython)
            {
                Title.Text = "AutoCaption can't be installed yet";
                About.Text = last;
                Footer(false, "Try again", CheckPC);
                Main.Focus();
                return;
            }
            models = folder;
            if (code == NoPython)
                using (var list = new StreamReader(Resource("items.txt")))      // the same list, from when this was built
                    json = list.ReadToEnd().Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries).ToList();
            var read = new JavaScriptSerializer();
            var items = new List<Item>();
            foreach (string line in json)
            {
                var item = read.Deserialize<Item>(line);
                if (item.key != null) items.Add(item);
                else models = (string)read.Deserialize<Dictionary<string, object>>(line)["models"];
            }

            if (code == NoPython) foreach (var item in items) item.there = There(item.key);
            var before = Ticks.ToDictionary(t => t.Item.key, t => t.Checked);       // after Back, what they had ticked
            foreach (var old in Ticks) old.Dispose();
            Ticks.Clear();
            foreach (var item in items.Where(i => !i.there))
            {
                var tick = new Tick(item, strong, body);
                if (before.ContainsKey(item.key)) tick.Checked = before[item.key];
                tick.CheckedChanged += delegate { Follow(tick); };
                Ticks.Add(tick);
                rows.Controls.Add(tick);
            }
            chosen = leftOut = new List<Item>();
            if (Ticks.Count == 0)
            {
                Run();      // only the shortcut and the check
                return;
            }
            string there = string.Join(", ", items.Where(i => i.there).Select(i => i.title));
            Already.Text = (there == "" ? "" : "Already there: " + there + ".")
                + (code == NoPython ? (there == "" ? "" : " ") + "Without Python, Setup can't look for the rest yet. It skips what turns out to be there." : "");
            Already.Height = Tall(Already) + Look.Px(2);
            Show(ListPage, (int)Math.Ceiling((Already.Bottom + ArrangeRows()) / Look.Scale) + 12 + 124, download);
            ArrangeRows();
            ShowTotal();
        }

        static int Tall(Label label)
        {
            return TextRenderer.MeasureText(label.Text, label.Font, new Size(label.Width - Look.Px(6), 0),
                                            TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix).Height;
        }

        bool following;

        /// <summary>Ticking one ticks what it needs; unticking one unticks what needs it.</summary>
        void Follow(Tick changed)
        {
            if (following) return;
            following = true;
            for (bool more = true; more;)
            {
                more = false;
                foreach (var one in Ticks.Where(t => t.Checked))
                    foreach (var other in Ticks.Where(t => !t.Checked && one.Item.needs.Contains(t.Item.key)).ToList())
                    {
                        if (changed.Checked) other.Checked = true;
                        else one.Checked = false;
                        more = true;
                    }
            }
            following = false;
            ArrangeRows();
            ShowTotal();
        }

        /// <summary>Puts the rows under each other, with the token under the speaker model. Gives their height together.</summary>
        int ArrangeRows()
        {
            int y = Already.Bottom + Look.Px(12), tab = 0;
            rows.SetBounds(Look.Px(Side - 3), y, Look.Px(Inner + 3), Look.Px(high - 124) - y);
            bool token = Ticks.Any(t => t.Item.key == "speaker" && t.Checked);
            links.Visible = Token.Visible = token;
            int all = Ticks.Count * Look.Px(30) + (token ? Look.Px(74) : 0);
            int w = rows.Width - (all > rows.Height ? SystemInformation.VerticalScrollBarWidth + Look.Px(6) : 0), indent = Look.Px(30);
            y = rows.AutoScrollPosition.Y;
            foreach (var tick in Ticks)
            {
                tick.SetBounds(0, y, w, Look.Px(30));
                tick.TabIndex = tab++;
                y += tick.Height;
                if (!token || tick.Item.key != "speaker") continue;
                links.SetBounds(indent - Look.Px(1), y, w - indent, Look.Px(22));
                Token.SetBounds(indent, y + Look.Px(26), w - indent, Look.Px(34));
                links.TabIndex = tab++;
                Token.TabIndex = tab++;
                y += Look.Px(74);
            }
            Total.Top = Look.Px(high - 110);
            ListMessage.Top = Look.Px(high - 76);
            Put(ListPage, back, W - Side - 170 - 8 - 76, high - 71, 76, 34);
            Put(ListPage, download, W - Side - 170, high - 71, 170, 34);
            return all;
        }

        void ShowTotal()
        {
            var ticked = Ticks.Where(t => t.Checked).Select(t => t.Item).ToList();
            double gb = ticked.Sum(i => i.size);
            double? free = Free(models);
            Total.Text = (ticked.Any(i => i.most) ? "Up to " : "") + Item.Size(gb) + " to download"
                + (free == null ? "" : string.Format(", {0:0} GB free on {1}:", Math.Floor(free.Value), char.ToUpper(models[0])));
            ListMessage.Text = free < gb * Unpacked ? string.Format("Not enough space: it takes about {0:0} GB.", Math.Ceiling(gb * Unpacked)) : "";
        }

        internal void Download()
        {
            chosen = Ticks.Where(t => t.Checked).Select(t => t.Item).ToList();
            leftOut = Ticks.Where(t => !t.Checked).Select(t => t.Item).ToList();
            if (chosen.Any(i => i.key == "speaker") && Token.Box.Text.Trim() == "")
            {
                ListMessage.Text = "Paste the token, or untick the speaker model.";
                Token.Box.Focus();
                return;
            }
            Run();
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
            Show(Page2, Math.Max(high, 440), null);
            reasons = new Dictionary<string, string>();
            open = new List<string>();
            steps = new List<string> { chosen.Any(i => i.key == "python") ? "Python" : "Getting ready" };
            steps.AddRange(chosen.Where(i => i.key != "python").Select(i => i.title));
            steps.AddRange(LastSteps);
            step = 0;
            Log.Box.Clear();
            clock.Restart();
            ShowStep();
            Start("--yes --only=" + string.Join(",", chosen.Select(i => i.key)),
                  chosen.Any(i => i.key == "speaker") ? Token.Box.Text.Trim() : "");
        }

        /// <summary>Starts setup.cmd; Checked() or Finish() gets its exit code.</summary>
        void Start(string args, string token)
        {
            lines = new Lines();
            last = "";
            Footer(false, null, null);
            try { Running = new Tree(Command(folder, args, token)); }
            catch (Exception e)
            {
                last = e.Message;
                Ended(1);
                return;
            }
            SetThreadExecutionState(0x80000001);        // the PC shouldn't fall asleep in the middle of it
            timer.Start();
        }

        void Poll()
        {
            int? code = Running.Ended();                // asked first, so its last words are still read
            lines.Add(Running.Take(), Read);
            if (code != null) lines.Add("\n", Read);
            if (!checking) ShowLog();
            if (code != null) Ended(code.Value);
            else if (!checking) ShowStep();
        }

        void Ended(int code)
        {
            timer.Stop();
            SetThreadExecutionState(0x80000000);
            if (Running != null) Running.Stop();
            Running = null;
            if (checking) Checked(code);
            else Finish(code);
        }

        /// <summary>One whole line that setup printed.</summary>
        void Read(string line)
        {
            if (checking && line.StartsWith("{")) json.Add(line);
            if (line.Trim() != "") last = line.Trim();
            if (checking) return;
            int i = steps.IndexOf(line);
            if (i > step)
            {
                step = i;
                clock.Restart();
            }
            var said = Regex.Match(line, "^  Not done: (.+)");
            if (said.Success) reasons[steps[step]] = said.Groups[1].Value;
            said = Regex.Match(line, @"^Still open: (.+?)\. Run setup");
            if (said.Success) open = said.Groups[1].Value.Split(new[] { ", " }, StringSplitOptions.None).ToList();
        }

        void ShowStep()
        {
            Title.Text = steps[step];
            string time = clock.Elapsed.ToString(clock.Elapsed.TotalHours >= 1 ? @"h\:mm\:ss" : @"m\:ss");
            bar.AccessibleName = "Step " + (step + 1) + " of " + steps.Count;
            About.Text = bar.AccessibleName + ", " + time + " so far";
            bar.Value = (float)step / steps.Count;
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
            bool speakersOpen = open.Count == 1 && chosen.Any(i => i.key == "speaker" && i.title == open[0]);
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
                if (chosen.Count + leftOut.Count == 0) About.Text = "Nothing was missing. " + About.Text;
                if (speakersOpen)
                    About.Text = "It doesn't tell the speakers apart yet. "
                        + (reasons.ContainsKey(open[0]) ? reasons[open[0]] + " " : "") + "Then run this Setup again.";
                if (leftOut.Count > 0)
                    About.Text += "\nLeft out: " + string.Join(", ", leftOut.Select(i => i.title)) + ". To add them, run this Setup again.";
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
            Main.Focus();
        }

        /// <summary>The row under the log. ask: the question with Stop. main: the main button's text, or null for none.</summary>
        void Footer(bool ask, string main, Action action)
        {
            Ask.Visible = stop.Visible = ask;
            Main.Visible = main != null;
            Main.Text = main ?? "";
            mainAction = action;
            AcceptButton = main == null ? null : Main;
            Arrange();
        }

        void Arrange()
        {
            About.Height = Math.Min(Tall(About) + Look.Px(2), Look.Px(150));
            int y = About.Bottom + Look.Px(12);
            Log.Visible = steps != null;
            bar.Visible = steps != null && (mainAction == null || Running != null);
            if (bar.Visible)
            {
                bar.SetBounds(Look.Px(Side), y, Look.Px(Inner), Look.Px(6));
                y = bar.Bottom + Look.Px(16);
            }
            Log.SetBounds(Look.Px(Side), y, Look.Px(Inner), Look.Px(Main.Visible ? high - 88 : high - Side) - y);
            Log.Box.ScrollToCaret();
            int w = Ask.Visible ? 86 : 160;
            Ask.Top = Look.Px(high - 76);
            Put(Page2, stop, W - Side - 188, high - 71, 86, 34);
            Put(Page2, Main, W - Side - w, high - 71, w, 34);
        }

        // --- closing ---

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            base.OnFormClosing(e);
            if (Running == null) return;
            if (checking || e.CloseReason != CloseReason.UserClosing)       // nothing to lose yet, or Windows shuts down
            {
                timer.Stop();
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
