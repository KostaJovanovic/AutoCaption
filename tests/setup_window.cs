// Drives the setup window (installer/Setup.cs) far off the screen with a stand-in for setup.cmd, and saves pictures of it.
// Built and started by tests/setup_window.py. The real setup.cmd is only asked for its --dry-run.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace AutoCaption
{
    sealed class OffScreen : SetupWindow
    {
        public OffScreen()
        {
            StartPosition = FormStartPosition.Manual;
            Location = new Point(-20000, -20000);
            ShowInTaskbar = false;
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override CreateParams CreateParams
        {
            get
            {
                var p = base.CreateParams;
                p.ExStyle |= 0x08000000 | 0x80;     // WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
                return p;
            }
        }
    }

    static class SetupTest
    {
        static string work, fake;

        [System.Runtime.InteropServices.DllImport("user32")]
        static extern IntPtr SendMessage(IntPtr window, int message, IntPtr w, IntPtr l);

        [STAThread]
        static int Main(string[] args)
        {
            // working folder, the stand-in's Python file, the real app's zip, where to write the results
            work = args[0];
            fake = File.ReadAllText(args[1]);
            var results = new StreamWriter(args[3], false, new UTF8Encoding(false)) { AutoFlush = true };
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                Real(args[2], results);
                foreach (float scale in new[] { 1f, 1.5f, 2f })
                {
                    Look.Scale = scale;
                    Windows((int)(scale * 100));
                }
                results.WriteLine("ALL OK");
                return 0;
            }
            catch (Exception e)
            {
                results.WriteLine(e);
                return 1;
            }
        }

        static void Check(bool ok, string what) { if (!ok) throw new Exception("Wrong: " + what); }

        static void Wait(Func<bool> until, string what)
        {
            var clock = Stopwatch.StartNew();
            while (!until())
            {
                Check(clock.Elapsed.TotalSeconds < 30, "waited too long for " + what);
                Application.DoEvents();
                Thread.Sleep(20);
            }
            Application.DoEvents();
        }

        static void Picture(Form window, Panel page, string name)
        {
            Application.DoEvents();
            using (var picture = new Bitmap(page.Width, page.Height))
            {
                page.DrawToBitmap(picture, new Rectangle(Point.Empty, page.Size));
                picture.Save(Path.Combine(work, name + ".png"));
            }
        }

        /// <summary>The packaged app: unpacked, and its own setup.cmd started the way the window does it.</summary>
        static void Real(string zip, StreamWriter results)
        {
            string folder = Path.Combine(work, "Прави & прави's (1)", "AutoCaption");
            Directory.CreateDirectory(Path.Combine(folder, "models"));
            File.WriteAllText(Path.Combine(folder, "models", "mine.txt"), "mine");
            File.WriteAllText(Path.Combine(folder, "README.md"), "older");
            for (int i = 0; i < 2; i++) using (var z = File.OpenRead(zip)) SetupWindow.Unpack(z, folder);
            Check(File.ReadAllText(Path.Combine(folder, "models", "mine.txt")) == "mine", "a file that isn't the app's");
            Check(File.ReadAllText(Path.Combine(folder, "README.md")).Contains("AutoCaption"), "README.md isn't replaced");
            var tree = new Tree(SetupWindow.Command(folder, "--dry-run", ""));
            Wait(() => tree.Ended() != null, "setup.cmd --dry-run");
            string said = tree.Take();
            results.WriteLine(said);
            Check(tree.Ended() == 0 && said.Contains("nothing was changed") && said.Contains(folder), "setup.cmd --dry-run");
            tree.Stop();
        }

        static Stream App()
        {
            var zip = new MemoryStream();
            using (var z = new ZipArchive(zip, ZipArchiveMode.Create, true))
                foreach (var file in new[] { new[] { "setup.cmd", "@py -3 -B \"%~dp0fake.py\" %*\r\n" }, new[] { "fake.py", fake },
                                             new[] { "autocaption/setup.py", "" }, new[] { "AutoCaption.lnk", "link" } })
                    using (var w = new StreamWriter(z.CreateEntry(file[0]).Open())) w.Write(file[1]);
            zip.Position = 0;
            return zip;
        }

        static bool Alive(int id)
        {
            try { return !Process.GetProcessById(id).HasExited; }
            catch (ArgumentException) { return false; }
        }

        static OffScreen Start(string folder, string how)
        {
            Environment.SetEnvironmentVariable("FAKE", how);
            var window = new OffScreen();
            window.Show();
            window.Folder.Box.Text = folder;
            return window;
        }

        static void Windows(int percent)
        {
            string end = " " + percent, folder = Path.Combine(work, "Ђорђе & Ćira (test)" + end, "AutoCaption");
            string links = Path.Combine(work, "links" + end);
            Directory.CreateDirectory(links);
            SetupWindow.LinkFolders = new[] { links };
            SetupWindow.AppFiles = App;
            uint options;
            FolderDialog.Make().GetOptions(out options);
            Check((options & 0x60) == 0x60, "the folder dialog's options");

            // the folder
            var w = Start("AutoCaption", "ready");
            w.Install();
            Check(w.Page1.Visible && w.Message.Text.StartsWith("Type the whole path"), "a path that isn't whole");
            Picture(w, w.Page1, "1 folder wrong" + end);
            string git = Path.Combine(work, "source" + end, "AutoCaption");
            Directory.CreateDirectory(Path.Combine(git, ".git"));
            w.Folder.Box.Text = git;
            w.Install();
            Check(w.Page1.Visible && w.Message.Text.Contains("source code") && !File.Exists(Path.Combine(git, "setup.cmd")), "a repository");
            w.Folder.Box.Text = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) + @"\Programs\AutoCaption";
            w.Token.Box.Text = "hf_secret";
            Check(w.Space.Text.Contains("GB free on "), "free space");
            Picture(w, w.Page1, "1 folder" + end);

            // all goes well, among files that aren't the app's
            string shared = Path.GetDirectoryName(folder);
            Directory.CreateDirectory(shared);
            File.WriteAllText(Path.Combine(shared, "other.txt"), "");
            w.Folder.Box.Text = shared;
            w.Install();
            if (w.InstallButton.Text == "Install anyway") w.Install();
            Check(w.Page2.Visible && File.Exists(Path.Combine(folder, "setup.cmd")), "the folder inside the picked one");
            Wait(() => w.Log.Box.Text.Contains("model.bin: 4"), "progress");
            Check(w.Title.Text == "Whisper model (large-v3)" && w.About.Text.StartsWith("Step 7 of 13, 0:0"), "the step: " + w.About.Text);
            Picture(w, w.Page2, "2 running" + end);
            Wait(() => w.Running == null, "the end");
            string log = w.Log.Box.Text;
            Check(w.Title.Text == "AutoCaption is ready" && w.Main.Text == "Open AutoCaption", "ready: " + w.About.Text);
            Check(log.Contains("model.bin: 100%\r\n") && !log.Contains("99%") && !log.Contains("\x1b"), "progress on one line");
            Check(log.Contains("first file 2\r\nsecond file 2\r\n") && !log.Contains("file 1"), "two progress lines");
            Check(log.Contains(folder) && log.Contains("token 'hf_secret'") && log.Contains("input ''"), "what setup.cmd gets");
            Check(File.Exists(Path.Combine(links, "AutoCaption.lnk")), "the shortcut");
            Check(SetupWindow.UsualFolder() == folder, "the folder is remembered");
            Check(w.Main.Focused, "the keyboard is at the button, not at " + w.ActiveControl);
            Picture(w, w.Page2, "3 ready" + end);
            SendMessage(w.Handle, 0x127, (IntPtr)0x10002, IntPtr.Zero);     // as after a Tab: the focus ring shows
            Picture(w, w.Page2, "3 ready with keyboard" + end);
            w.Close();

            // something failed, and works the second time
            w = Start(folder, "fail");
            w.Install();
            Wait(() => w.Running == null, "the failure");
            Check(w.Title.Text == "Not finished yet" && w.About.Text.Contains("FFmpeg (reads and writes video): winget, which")
                  && w.About.Text.Contains("Check: WebView2") && w.Main.Text == "Try again", "what is open: " + w.About.Text);
            Picture(w, w.Page2, "3 failed" + end);
            Environment.SetEnvironmentVariable("FAKE", "speakers");
            w.Main.PerformClick();
            Wait(() => w.Running == null, "the second try");
            Check(w.Title.Text == "AutoCaption is ready" && w.About.Text.StartsWith("It doesn't tell the speakers apart yet."), "speakers: " + w.About.Text);
            Check(w.Log.Box.Text.Contains("token ''"), "an empty token");
            Picture(w, w.Page2, "3 ready without speakers" + end);
            w.Close();

            // it can't even start
            w = Start(folder, "driver");
            w.Install();
            Wait(() => w.Running == null, "the driver");
            Check(w.About.Text.StartsWith("The NVIDIA driver is too old: Ђ"), "the error: " + w.About.Text);
            Picture(w, w.Page2, "3 stopped" + end);
            w.Close();

            // stopped in the middle
            w = Start(folder, "slow");
            w.Install();
            Wait(() => w.Log.Box.Text.Contains("processes "), "the slow step");
            var ids = w.Log.Box.Lines.First(l => l.Contains("processes ")).Trim().Split(' ').Skip(1).Select(int.Parse).ToList();
            Check(ids.Count == 2 && ids.All(Alive), "the processes run");
            w.Close();
            Check(!w.IsDisposed && w.Ask.Visible && w.Main.Text == "Go on", "it asks");
            Picture(w, w.Page2, "2 asking" + end);
            w.Main.PerformClick();
            Check(!w.Ask.Visible && !w.Main.Visible && ids.All(Alive), "going on");
            w.Close();
            w.Second.PerformClick();
            Check(w.IsDisposed, "it closes");
            Wait(() => !ids.Any(Alive), "the processes to end");
        }
    }
}
