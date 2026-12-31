using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
using System.Text;
using Microsoft.Win32;

namespace KeyFlowInstaller
{
    [ComImport]
    [Guid("000214F9-0000-0000-C000-000000000046")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellLinkW
    {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszFile, int cchMaxPath, IntPtr pfd, int fFlags);
        void GetIDList(out IntPtr ppidl);
        void SetIDList(IntPtr pidl);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszName, int cchMaxName);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszDir, int cchMaxPath);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszArgs, int cchMaxPath);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
        void GetHotkey(out short pwHotkey);
        void SetHotkey(short wHotkey);
        void GetShowCmd(out int piShowCmd);
        void SetShowCmd(int iShowCmd);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszIconPath, int cchIconPath, out int piIcon);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, int dwReserved);
        void Resolve(IntPtr hwnd, int fFlags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
    }

    [ComImport]
    [Guid("0000010b-0000-0000-C000-000000000046")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPersistFile
    {
        void GetClassID(out Guid pClassID);
        [PreserveSig]
        int IsDirty();
        void Load([MarshalAs(UnmanagedType.LPWStr)] string pszFileName, int dwMode);
        void Save([MarshalAs(UnmanagedType.LPWStr)] string pszFileName, bool fRemember);
        void SaveCompleted([MarshalAs(UnmanagedType.LPWStr)] string pszFileName);
        void GetCurFile([MarshalAs(UnmanagedType.LPWStr)] out string ppszFileName);
    }

    sealed class InstallOptions
    {
        public bool Silent;
        public bool NoRelaunch;
        public bool NoShortcuts;
        public bool ShowHelp;
        public int WaitPid;
        public string InstallDir;

        public static InstallOptions Parse(string[] args)
        {
            InstallOptions options = new InstallOptions();
            if (args == null)
            {
                return options;
            }
            for (int i = 0; i < args.Length; i++)
            {
                string arg = (args[i] == null ? "" : args[i]).Trim();
                if (string.Equals(arg, "/S", StringComparison.OrdinalIgnoreCase))
                {
                    options.Silent = true;
                }
                else if (string.Equals(arg, "/NORELAUNCH", StringComparison.OrdinalIgnoreCase))
                {
                    options.NoRelaunch = true;
                }
                else if (string.Equals(arg, "/NOSHORTCUTS", StringComparison.OrdinalIgnoreCase))
                {
                    options.NoShortcuts = true;
                }
                else if (string.Equals(arg, "/HELP", StringComparison.OrdinalIgnoreCase)
                         || string.Equals(arg, "/?", StringComparison.OrdinalIgnoreCase))
                {
                    options.ShowHelp = true;
                }
                else if (arg.StartsWith("/DIR=", StringComparison.OrdinalIgnoreCase))
                {
                    string value = arg.Substring(5).Trim().Trim('"');
                    if (value.Length > 0)
                    {
                        options.InstallDir = Path.GetFullPath(value);
                    }
                }
                else if (arg.StartsWith("/WAITPID=", StringComparison.OrdinalIgnoreCase))
                {
                    int pid;
                    if (int.TryParse(arg.Substring(9).Trim(), out pid))
                    {
                        options.WaitPid = pid;
                    }
                }
            }
            return options;
        }
    }

    interface IInstallProgress
    {
        void Report(int percent, string message);
    }

    sealed class InstallerException : Exception
    {
        public InstallerException(string message) : base(message) { }
    }

    static class InstallerEngine
    {
        private const string ResourceName = "KeyFlow.App.zip";

        public static string DefaultInstallDir()
        {
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs",
                BuildInfo.InstallDirName);
        }

        public static void Run(InstallOptions options, IInstallProgress progress)
        {
            string installDir = options.InstallDir;
            if (string.IsNullOrEmpty(installDir))
            {
                installDir = DefaultInstallDir();
            }
            installDir = Path.GetFullPath(installDir);
            WriteLog("开始安装 " + BuildInfo.DisplayName + " " + BuildInfo.Version + " 到 " + installDir);
            WaitForParent(options.WaitPid);
            EnsureNotRunning();
            ExtractApplication(installDir, progress);
            WriteLog("程序文件已解压");
            if (!options.NoShortcuts)
            {
                try
                {
                    CreateShortcuts(installDir);
                    WriteLog("快捷方式已创建");
                }
                catch (Exception ex)
                {
                    WriteLog("创建快捷方式失败（程序已安装，可手动启动）：" + ex.Message);
                }
                try
                {
                    RegisterUninstall(installDir);
                    WriteLog("卸载注册表项已写入");
                }
                catch (Exception ex)
                {
                    WriteLog("写入卸载注册表项失败：" + ex.Message);
                }
            }
            if (!options.NoRelaunch)
            {
                StartApplication(installDir);
            }
            WriteLog("安装完成");
        }

        private static void WaitForParent(int pid)
        {
            if (pid <= 0)
            {
                return;
            }
            try
            {
                Process parent = Process.GetProcessById(pid);
                if (!parent.WaitForExit(30000))
                {
                    throw new InstallerException("等待旧版本退出超时，请先手动退出迷路的keyflow 后再更新。");
                }
            }
            catch (ArgumentException)
            {
                // The old process has already exited.
            }
            catch (InvalidOperationException)
            {
                // The old process has already exited.
            }
        }

        private static void EnsureNotRunning()
        {
            Process[] running = Process.GetProcessesByName(Path.GetFileNameWithoutExtension(BuildInfo.ExeName));
            for (int i = 0; i < running.Length; i++)
            {
                try
                {
                    if (running[i].Id != Process.GetCurrentProcess().Id)
                    {
                        throw new InstallerException("迷路的keyflow 正在运行，请先完全退出后再安装或更新。");
                    }
                }
                finally
                {
                    running[i].Dispose();
                }
            }
        }

        private static void ExtractApplication(string installDir, IInstallProgress progress)
        {
            using (Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream(ResourceName))
            {
                if (resource == null)
                {
                    throw new InstallerException("安装包内容缺失，无法安装。");
                }
                Directory.CreateDirectory(installDir);
                string root = installDir.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
                using (ZipArchive archive = new ZipArchive(resource, ZipArchiveMode.Read))
                {
                    int total = Math.Max(1, archive.Entries.Count);
                    int index = 0;
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        index++;
                        string name = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                        if (string.IsNullOrEmpty(name))
                        {
                            continue;
                        }
                        string destination = Path.GetFullPath(Path.Combine(installDir, name));
                        string destinationWithSep = destination + Path.DirectorySeparatorChar;
                        if (!destinationWithSep.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new InstallerException("安装包包含无效路径：" + name);
                        }
                        string relative = name.TrimStart(Path.DirectorySeparatorChar);
                        if (relative.Equals("data", StringComparison.OrdinalIgnoreCase)
                            || relative.StartsWith("data" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        {
                            // User data is never shipped or overwritten.
                            continue;
                        }
                        if (entry.FullName.EndsWith("/", StringComparison.Ordinal))
                        {
                            Directory.CreateDirectory(destination);
                        }
                        else
                        {
                            Directory.CreateDirectory(Path.GetDirectoryName(destination));
                            using (Stream source = entry.Open())
                            using (FileStream target = File.Create(destination))
                            {
                                source.CopyTo(target);
                            }
                        }
                        if (progress != null)
                        {
                            progress.Report(index * 100 / total, "正在安装程序文件 " + index + "/" + total);
                        }
                    }
                }
            }
        }

        private static void CreateShortcuts(string installDir)
        {
            string exe = Path.Combine(installDir, BuildInfo.ExeName);
            if (!File.Exists(exe))
            {
                throw new InstallerException("安装后没有找到主程序：" + exe);
            }
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
            if (!string.IsNullOrEmpty(desktop))
            {
                CreateShortcut(Path.Combine(desktop, BuildInfo.DisplayName + ".lnk"), exe, installDir,
                                BuildInfo.DisplayName, "迷路的keyflow 键鼠自动化");
            }
            if (!string.IsNullOrEmpty(programs))
            {
                CreateShortcut(Path.Combine(programs, BuildInfo.DisplayName + ".lnk"), exe, installDir,
                                BuildInfo.DisplayName, "迷路的keyflow 键鼠自动化");
            }
        }

        private static void CreateShortcut(string linkPath, string target, string workingDirectory,
                                           string iconPath, string description)
        {
            Guid shellLinkClass = new Guid("00021401-0000-0000-C000-000000000046");
            Type shellLinkType = Type.GetTypeFromCLSID(shellLinkClass);
            if (shellLinkType == null)
            {
                throw new InstallerException("系统不支持创建快捷方式。");
            }
            object linkObject = null;
            try
            {
                linkObject = Activator.CreateInstance(shellLinkType);
                IShellLinkW link = (IShellLinkW)linkObject;
                link.SetPath(target);
                link.SetWorkingDirectory(workingDirectory);
                link.SetDescription(description);
                link.SetIconLocation(iconPath, 0);
                ((IPersistFile)link).Save(linkPath, true);
            }
            finally
            {
                if (linkObject != null)
                {
                    Marshal.ReleaseComObject(linkObject);
                }
            }
        }

        private static void RegisterUninstall(string installDir)
        {
            string exe = Path.Combine(installDir, BuildInfo.ExeName);
            string uninstaller = Path.Combine(installDir, "KeyFlowUninstall.exe");
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(
                       "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\MiLuDeKeyFlow"))
            {
                if (key == null)
                {
                    return;
                }
                key.SetValue("DisplayName", BuildInfo.DisplayName);
                key.SetValue("DisplayVersion", BuildInfo.Version);
                key.SetValue("Publisher", BuildInfo.DisplayName);
                key.SetValue("InstallLocation", installDir);
                key.SetValue("DisplayIcon", exe + ",0");
                key.SetValue("UninstallString", "\"" + uninstaller + "\"");
                key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
        }

        private static void StartApplication(string installDir)
        {
            string exe = Path.Combine(installDir, BuildInfo.ExeName);
            ProcessStartInfo info = new ProcessStartInfo(exe);
            info.WorkingDirectory = installDir;
            info.UseShellExecute = true;
            Process.Start(info);
        }

        public static void WriteLog(string message)
        {
            string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + message + Environment.NewLine;
            try
            {
                string dir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "MiLuDeKeyFlow");
                Directory.CreateDirectory(dir);
                File.AppendAllText(Path.Combine(dir, "install.log"), line);
            }
            catch (Exception)
            {
            }
            try
            {
                string fallback = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "install.log");
                File.AppendAllText(fallback, line);
            }
            catch (Exception)
            {
            }
        }
    }

    sealed class FormProgress : IInstallProgress
    {
        private readonly InstallerForm form;

        public FormProgress(InstallerForm form)
        {
            this.form = form;
        }

        public void Report(int percent, string message)
        {
            form.ReportProgress(percent, message);
        }
    }

    sealed class InstallerForm : Form
    {
        private readonly InstallOptions options;
        private readonly TextBox pathBox;
        private readonly Button installButton;
        private readonly Button closeButton;
        private readonly ProgressBar progressBar;
        private readonly Label statusLabel;
        private bool working;

        public InstallerForm(InstallOptions options)
        {
            this.options = options;
            this.Text = "安装 " + BuildInfo.DisplayName;
            this.FormBorderStyle = FormBorderStyle.FixedDialog;
            this.MaximizeBox = false;
            this.MinimizeBox = false;
            this.StartPosition = FormStartPosition.CenterScreen;
            this.ClientSize = new Size(560, 338);
            this.BackColor = Color.FromArgb(247, 250, 248);
            this.Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Regular);
            try
            {
                this.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            }
            catch (Exception)
            {
            }

            Label title = new Label();
            title.Text = "安装 " + BuildInfo.DisplayName;
            title.Font = new Font("Microsoft YaHei UI", 20F, FontStyle.Bold);
            title.AutoSize = true;
            title.Location = new Point(26, 16);
            this.Controls.Add(title);

            Label subtitle = new Label();
            subtitle.Text = "版本 " + BuildInfo.Version + " · 一键安装或原地更新，保留你的项目数据";
            subtitle.ForeColor = Color.FromArgb(74, 95, 86);
            subtitle.AutoSize = true;
            subtitle.Location = new Point(30, 60);
            this.Controls.Add(subtitle);

            Label pathLabel = new Label();
            pathLabel.Text = "安装位置";
            pathLabel.ForeColor = Color.FromArgb(74, 95, 86);
            pathLabel.AutoSize = true;
            pathLabel.Location = new Point(30, 100);
            this.Controls.Add(pathLabel);

            pathBox = new TextBox();
            string initialDir = options.InstallDir;
            if (string.IsNullOrEmpty(initialDir))
            {
                initialDir = InstallerEngine.DefaultInstallDir();
            }
            pathBox.Text = initialDir;
            pathBox.Location = new Point(30, 122);
            pathBox.Width = 420;
            this.Controls.Add(pathBox);

            Button browseButton = new Button();
            browseButton.Text = "浏览…";
            browseButton.Location = new Point(456, 120);
            browseButton.Size = new Size(74, 27);
            browseButton.Click += delegate
            {
                FolderBrowserDialog dialog = new FolderBrowserDialog();
                dialog.Description = "选择安装位置";
                dialog.SelectedPath = pathBox.Text;
                if (dialog.ShowDialog(this) == DialogResult.OK)
                {
                    pathBox.Text = dialog.SelectedPath;
                }
            };
            this.Controls.Add(browseButton);

            Label note = new Label();
            note.Text = "升级时只会覆盖程序文件，data 文件夹里的项目、素材和设置会保留。\n安装位置以当前用户为准，不需要管理员权限；启动应用时仍会按需申请管理员权限。";
            note.ForeColor = Color.FromArgb(90, 105, 98);
            note.AutoSize = false;
            note.Size = new Size(500, 42);
            note.Location = new Point(30, 158);
            this.Controls.Add(note);

            statusLabel = new Label();
            statusLabel.Text = "点击“一键安装”开始安装。";
            statusLabel.AutoSize = false;
            statusLabel.Size = new Size(500, 22);
            statusLabel.Location = new Point(30, 206);
            this.Controls.Add(statusLabel);

            progressBar = new ProgressBar();
            progressBar.Minimum = 0;
            progressBar.Maximum = 100;
            progressBar.Value = 0;
            progressBar.Location = new Point(30, 232);
            progressBar.Size = new Size(500, 20);
            this.Controls.Add(progressBar);

            closeButton = new Button();
            closeButton.Text = "关闭";
            closeButton.Location = new Point(288, 278);
            closeButton.Size = new Size(86, 34);
            closeButton.Click += delegate
            {
                if (!working)
                {
                    this.Close();
                }
            };
            this.Controls.Add(closeButton);

            installButton = new Button();
            installButton.Text = "一键安装";
            installButton.Location = new Point(386, 278);
            installButton.Size = new Size(144, 34);
            installButton.BackColor = Color.FromArgb(15, 107, 92);
            installButton.ForeColor = Color.White;
            installButton.FlatStyle = FlatStyle.Flat;
            installButton.FlatAppearance.BorderColor = Color.FromArgb(15, 107, 92);
            installButton.Click += delegate
            {
                this.StartInstall();
            };
            this.Controls.Add(installButton);
            this.AcceptButton = installButton;
            this.CancelButton = closeButton;
            this.FormClosing += delegate(object sender, FormClosingEventArgs e)
            {
                if (working)
                {
                    e.Cancel = true;
                }
            };
        }

        private void StartInstall()
        {
            if (working)
            {
                return;
            }
            string dir = pathBox.Text.Trim();
            if (dir.Length == 0)
            {
                MessageBox.Show(this, "请先选择安装位置。", BuildInfo.DisplayName,
                                MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }
            options.InstallDir = dir;
            working = true;
            pathBox.Enabled = false;
            installButton.Enabled = false;
            closeButton.Enabled = false;
            progressBar.Value = 0;
            statusLabel.Text = "正在准备安装…";
            Thread worker = new Thread(delegate()
            {
                string error = null;
                try
                {
                    InstallerEngine.Run(options, new FormProgress(this));
                }
                catch (Exception ex)
                {
                    error = ex.Message;
                }
                this.ReportFinished(error);
            });
            worker.IsBackground = true;
            worker.Start();
        }

        public void ReportProgress(int percent, string message)
        {
            if (this.IsDisposed)
            {
                return;
            }
            if (this.InvokeRequired)
            {
                this.BeginInvoke(new Action<int, string>(this.ReportProgress), percent, message);
                return;
            }
            progressBar.Value = Math.Max(0, Math.Min(100, percent));
            statusLabel.Text = message;
        }

        private void ReportFinished(string error)
        {
            if (this.IsDisposed)
            {
                return;
            }
            if (this.InvokeRequired)
            {
                this.BeginInvoke(new Action<string>(this.ReportFinished), error);
                return;
            }
            working = false;
            if (error != null)
            {
                pathBox.Enabled = true;
                installButton.Enabled = true;
                closeButton.Enabled = true;
                statusLabel.Text = "安装失败";
                MessageBox.Show(this, "安装失败：\n" + error, "安装 " + BuildInfo.DisplayName,
                                MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            progressBar.Value = 100;
            statusLabel.Text = "安装完成。";
            this.Close();
        }
    }

    static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            InstallOptions options = InstallOptions.Parse(args);
            if (options.ShowHelp)
            {
                MessageBox.Show(
                    "用法：迷路的keyflow-Setup.exe [/S] [/DIR=路径] [/WAITPID=进程号] [/NORELAUNCH] [/NOSHORTCUTS]\n\n" +
                    "直接双击会显示安装界面；/S 为静默安装，供程序内一键更新使用。",
                    "迷路的keyflow 安装程序", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return 0;
            }
            if (!options.Silent)
            {
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new InstallerForm(options));
                return 0;
            }
            try
            {
                InstallerEngine.Run(options, null);
                return 0;
            }
            catch (Exception ex)
            {
                InstallerEngine.WriteLog("安装失败：" + ex.ToString());
                return 1;
            }
        }
    }
}
