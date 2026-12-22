// Drives the setup window (installer/Setup.cs) far off the screen with a stand-in for setup.cmd, and saves pictures of it.
// Built and started by tests/setup_window.py. The real setup.cmd is only asked for its --check and --dry-run.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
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
        static string work, fake, end;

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
                SetupWindow.Resource = name => name == "app.zip" ? App() : Embedded(name);
                foreach (float scale in new[] { 1f, 1.5f, 2f })
                {
                    Look.Scale = scale;
                    end = " " + scale * 100;
                    Lists();
                    Windows();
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

        static void Picture(Panel page, string name)
        {
            Application.DoEvents();
            using (var picture = new Bitmap(page.Width, page.Height))
            {
                page.DrawToBitmap(picture, new Rectangle(Point.Empty, page.Size));
                picture.Save(Path.Combine(work, name + end + ".png"));
            }
        }

        static Stream Embedded(string name) { return Assembly.GetExecutingAssembly().GetManifestResourceStream(name); }

        static string Said(string folder, string args)
        {
            var tree = new Tree(SetupWindow.Command(folder, args, ""));
            Wait(() => tree.Ended() != null, "setup.cmd " + args);
            string said = tree.Take();
            Check(tree.Ended() == 0, "setup.cmd " + args + ": " + said);
            tree.Stop();
            return said;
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
            Func<string> files = () => string.Join("\n", Directory.GetFiles(folder, "*", SearchOption.AllDirectories)
                .Where(f => !f.EndsWith(".pyc")).Select(f => f + File.GetLastWriteTimeUtc(f).Ticks));
            string before = files(), said = Said(folder, "--check");
            results.WriteLine(said);
            Check(said.Split('\n').Count(l => l.StartsWith("{\"key\": ")) == 11 && said.StartsWith("{\"models\": "), "setup.cmd --check");
            foreach (string key in new[] { "webview2", "ffmpeg" })
                Check(said.Split('\n').First(l => l.StartsWith("{\"key\": \"" + key)).Contains("\"there\": true") == SetupWindow.There(key),
                      "without Python it finds the same: " + key);
            said = Said(folder, "--dry-run --only=ffmpeg,denoise");
            Check(said.Contains("nothing was changed") && said.Contains(folder) && said.Contains("\nDenoise model")
                  && !said.Contains("\nSpeech model"), "setup.cmd --dry-run: " + said);
            Check(before == files(), "looking changes nothing");
        }

        static Stream App()
        {
            string items;
            using (var r = new StreamReader(Embedded("items.txt"))) items = r.ReadToEnd();
            var zip = new MemoryStream();
            using (var z = new ZipArchive(zip, ZipArchiveMode.Create, true))
                foreach (var file in new[] { new[] { "setup.cmd", "@py -3 -B \"%~dp0fake.py\" %*\r\n" }, new[] { "fake.py", fake },
                                             new[] { "items.txt", items },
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

        static OffScreen Open(string folder, string how, string there)
        {
            Environment.SetEnvironmentVariable("FAKE", how);
            Environment.SetEnvironmentVariable("FAKE_THERE", there);
            var window = new OffScreen();
            window.Show();
            window.Folder.Box.Text = folder;
            return window;
        }

        /// <summary>The window with its list, or with what came instead of it.</summary>
        static OffScreen Listed(string folder, string how, string there)
        {
            var w = Open(folder, how, there);
            w.Unpack();
            Check(w.Page2.Visible && w.Title.Text == "Checking this PC" && !w.Log.Visible, "it looks first: " + w.Message.Text);
            Wait(() => w.ListPage.Visible || w.Running == null, "the check");
            return w;
        }

        static string Ticked(SetupWindow w) { return string.Join(",", w.Ticks.Where(t => t.Checked).Select(t => t.Item.key)); }

        static void TickAll(SetupWindow w) { foreach (var t in w.Ticks) t.Checked = true; }

        static void Lists()
        {
            string folder = Path.Combine(work, "lists" + end, "AutoCaption"), all;
            SetupWindow.LinkFolders = new string[0];
            var free = SetupWindow.Free;
            SetupWindow.Free = f => 250;

            var w = Listed(folder, "ready", "python");
            Check(Ticked(w) == "pywebview,webview2,ffmpeg" && w.Ticks.Count == 10 && !w.Token.Visible && w.Total.Text.StartsWith("411 MB to download"),
                  "ticked at first: " + Ticked(w));
            Picture(w.ListPage, "2 list first");
            TickAll(w);
            all = Ticked(w);
            Check(all == "pywebview,webview2,ffmpeg,speech-programs,speaker-programs,speech,speaker,text,denoise,llama", "all missing: " + all);
            Check(w.Already.Text == "Already there: Python." && w.Total.Text.StartsWith("15.3 GB to download, 250 GB free on"), w.Total.Text);
            Check(w.Token.Visible && w.ListMessage.Text == "", "the token");
            Func<string, Tick> tick = key => w.Ticks.First(t => t.Item.key == key);
            Check(!tick("pywebview").Enabled && !tick("webview2").Enabled && tick("ffmpeg").Enabled, "what can't be left out");
            Picture(w.ListPage, "2 list all");
            SendMessage(w.Handle, 0x127, (IntPtr)0x10002, IntPtr.Zero);     // as after a Tab: the focus ring shows
            tick("ffmpeg").Focus();
            w.Download();
            Check(w.ListPage.Visible && w.ListMessage.Text.StartsWith("Paste the token"), "no token");
            tick("speech").Focus();
            Picture(w.ListPage, "2 list no token");
            tick("speaker").Checked = false;
            Check(Ticked(w) == all.Replace("speaker-programs,", "").Replace("speaker,", "") && !w.Token.Visible && w.ListMessage.Text == "",
                  "without the speaker model: " + Ticked(w));
            tick("speech-programs").Checked = false;
            Check(Ticked(w) == "pywebview,webview2,ffmpeg", "without the speech programs: " + Ticked(w));
            Picture(w.ListPage, "2 list unticked");
            tick("llama").Checked = true;
            Check(Ticked(w) == "pywebview,webview2,ffmpeg,speech-programs,text,llama" && w.Total.Text.StartsWith("10.0 GB"), "with llama.cpp: " + Ticked(w));
            w.Download();
            Wait(() => w.Running == null, "the chosen ones");
            Check(w.Log.Box.Text.Contains("--only=pywebview,webview2,ffmpeg,speech-programs,text,llama'], token ''"), w.Log.Box.Text);
            Check(w.Title.Text == "AutoCaption is ready" && w.About.Text.Contains("Left out: Speaker programs (pyannote.audio), Speech model"), w.About.Text);
            Picture(w.Page2, "4 ready left out");
            w.Close();

            w = Listed(folder, "ready", "python,pywebview,webview2,ffmpeg,speech-programs,speech,text,llama");
            Check(string.Join(",", w.Ticks.Select(t => t.Item.key)) == "speaker-programs,speaker,denoise" && Ticked(w) == "", "some missing: " + Ticked(w));
            tick("denoise").Checked = true;
            Picture(w.ListPage, "2 list some");
            w.back.PerformClick();
            Check(w.Page1.Visible && !w.ListPage.Visible, "back");
            w.Unpack();
            Wait(() => w.ListPage.Visible, "the list, again");
            Check(Ticked(w) == "denoise", "the ticks are kept: " + Ticked(w));
            w.Close();

            var look = SetupWindow.There;
            SetupWindow.There = key => key == "webview2";
            w = Listed(folder, "no python", "");
            Check(Ticked(w) == "python,pywebview,ffmpeg" && !tick("python").Enabled && w.Already.Text.StartsWith("Already there: WebView2 (Microsoft Edge). Without"),
                  "no Python: " + Ticked(w) + w.Already.Text);
            Picture(w.ListPage, "2 list no python");
            TickAll(w);
            Check(w.Total.Text.StartsWith("Up to 23.2 GB"), "no Python: " + w.Total.Text);
            w.Close();
            SetupWindow.There = look;

            SetupWindow.Free = f => 9;
            w = Listed(folder, "ready", "python,pywebview,webview2,ffmpeg");
            TickAll(w);
            Check(w.ListMessage.Text.StartsWith("Not enough space"), "not enough space");
            Picture(w.ListPage, "2 list no space");
            w.Close();
            SetupWindow.Free = free;

            w = Listed(folder, "ready", "all");
            Wait(() => w.Running == null && w.Main.Visible, "nothing missing");
            Check(w.Title.Text == "AutoCaption is ready" && w.About.Text.StartsWith("Nothing was missing.") && w.Main.Text == "Open AutoCaption"
                  && w.Log.Box.Text.Contains("--only='"), "nothing missing: " + w.About.Text);
            Picture(w.Page2, "4 ready nothing missing");
            w.Close();
        }

        static void Windows()
        {
            string folder = Path.Combine(work, "Ђорђе & Ćira (test)" + end, "AutoCaption"), links = Path.Combine(work, "links" + end);
            Directory.CreateDirectory(links);
            SetupWindow.LinkFolders = new[] { links };
            uint options;
            FolderDialog.Make().GetOptions(out options);
            Check((options & 0x60) == 0x60, "the folder dialog's options");

            // the folder
            var w = Open("AutoCaption", "ready", "python");
            w.Unpack();
            Check(w.Page1.Visible && w.Message.Text.StartsWith("Type the whole path"), "a path that isn't whole");
            Picture(w.Page1, "1 folder wrong");
            string git = Path.Combine(work, "source" + end, "AutoCaption");
            Directory.CreateDirectory(Path.Combine(git, ".git"));
            w.Folder.Box.Text = git;
            w.Unpack();
            Check(w.Page1.Visible && w.Message.Text.Contains("source code") && !File.Exists(Path.Combine(git, "setup.cmd")), "a repository");
            w.Folder.Box.Text = @"C:\Users\Name\AppData\Local\Programs\AutoCaption";
            Check(w.Space.Text.Contains("GB free on "), "free space");
            Picture(w.Page1, "1 folder");
            w.Close();

            // all goes well, among files that aren't the app's
            string shared = Path.GetDirectoryName(folder);
            Directory.CreateDirectory(shared);
            File.WriteAllText(Path.Combine(shared, "other.txt"), "");
            w = Listed(shared, "ready", "python");
            Check(File.Exists(Path.Combine(folder, "setup.cmd")), "the folder inside the picked one");
            TickAll(w);
            w.Token.Box.Text = "hf_secret";
            w.Download();
            Wait(() => w.Log.Box.Text.Contains("model.bin: 4"), "progress");
            Check(w.Title.Text == "Speech model (Whisper large-v3)" && w.About.Text.StartsWith("Step 7 of 13, 0:0"), "the step: " + w.About.Text);
            Picture(w.Page2, "3 running");
            Wait(() => w.Running == null, "the end");
            string log = w.Log.Box.Text;
            Check(w.Title.Text == "AutoCaption is ready" && w.Main.Text == "Open AutoCaption", "ready: " + w.About.Text);
            Check(log.Contains("model.bin: 100%\r\n") && !log.Contains("99%") && !log.Contains("\x1b"), "progress on one line");
            Check(log.Contains("first file 2\r\nsecond file 2\r\n") && !log.Contains("file 1"), "two progress lines");
            Check(log.Contains(folder) && log.Contains("token 'hf_secret'") && log.Contains("input ''"), "what setup.cmd gets");
            Check(File.Exists(Path.Combine(links, "AutoCaption.lnk")), "the shortcut");
            Check(SetupWindow.UsualFolder() == folder, "the folder is remembered");
            Check(w.Main.Focused, "the keyboard is at the button, not at " + w.ActiveControl);
            Picture(w.Page2, "4 ready");
            w.Close();

            // something failed, and works the second time
            w = Listed(folder, "fail", "python");
            TickAll(w);
            w.Token.Box.Text = "hf_secret";
            w.Download();
            Wait(() => w.Running == null, "the failure");
            Check(w.Title.Text == "Not finished yet" && w.About.Text.Contains("FFmpeg: winget, which")
                  && w.About.Text.Contains("Check: Settings folder") && w.Main.Text == "Try again", "what is open: " + w.About.Text);
            Picture(w.Page2, "4 failed");
            Environment.SetEnvironmentVariable("FAKE", "speakers");
            w.Main.PerformClick();
            Wait(() => w.Running == null, "the second try");
            Check(w.Title.Text == "AutoCaption is ready" && w.About.Text.StartsWith("It doesn't tell the speakers apart yet. Hugging"), "speakers: " + w.About.Text);
            Picture(w.Page2, "4 ready without speakers");
            w.Close();

            // it can't even start
            w = Listed(folder, "driver", "");
            Check(w.About.Text.StartsWith("The NVIDIA driver is too old: Ђ") && w.Main.Text == "Try again", "the error: " + w.About.Text);
            Picture(w.Page2, "2 can't");
            Environment.SetEnvironmentVariable("FAKE", "slow");
            w.Main.PerformClick();
            Wait(() => w.ListPage.Visible, "the check, again");

            // stopped in the middle
            TickAll(w);
            w.Token.Box.Text = "hf_secret";
            w.Download();
            Wait(() => w.Log.Box.Text.Contains("processes "), "the slow step");
            var ids = w.Log.Box.Lines.First(l => l.Contains("processes ")).Trim().Split(' ').Skip(1).Select(int.Parse).ToList();
            Check(ids.Count == 2 && ids.All(Alive), "the processes run");
            w.Close();
            Check(!w.IsDisposed && w.Ask.Visible && w.Main.Text == "Go on", "it asks");
            Picture(w.Page2, "3 asking");
            w.Main.PerformClick();
            Check(!w.Ask.Visible && !w.Main.Visible && ids.All(Alive), "going on");
            w.Close();
            w.stop.PerformClick();
            Check(w.IsDisposed, "it closes");
            Wait(() => !ids.Any(Alive), "the processes to end");
        }
    }
}
