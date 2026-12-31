using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
using Microsoft.Win32;

namespace KeyFlowInstaller
{
    static class UninstallerProgram
    {
        [STAThread]
        private static int Main(string[] args)
        {
            bool silent = false;
            for (int i = 0; i < args.Length; i++)
            {
                if (string.Equals(args[i], "/S", StringComparison.OrdinalIgnoreCase))
                {
                    silent = true;
                }
            }
            if (!silent)
            {
                DialogResult answer = MessageBox.Show(
                    "确定卸载 " + BuildInfo.DisplayName + " 吗？\n\n" +
                    "程序会被移除；项目、素材和设置所在的 data 文件夹会保留。",
                    "卸载 " + BuildInfo.DisplayName,
                    MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                if (answer != DialogResult.Yes)
                {
                    return 0;
                }
            }
            string installDir = Path.GetDirectoryName(Application.ExecutablePath);
            string self = Application.ExecutablePath;
            try
            {
                RemoveShortcuts();
                RemoveRegistry();
                RemoveProgramFiles(installDir, self);
                ScheduleSelfDelete(self);
                if (!silent)
                {
                    MessageBox.Show("已卸载 " + BuildInfo.DisplayName + "。\n\n项目数据（data 文件夹）已保留。",
                                    "卸载 " + BuildInfo.DisplayName,
                                    MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
                return 0;
            }
            catch (Exception ex)
            {
                if (!silent)
                {
                    MessageBox.Show("卸载时出错：\n" + ex.Message,
                                    "卸载 " + BuildInfo.DisplayName,
                                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                return 1;
            }
        }

        private static void RemoveShortcuts()
        {
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
            DeleteFileIfExists(Path.Combine(desktop, BuildInfo.DisplayName + ".lnk"));
            DeleteFileIfExists(Path.Combine(programs, BuildInfo.DisplayName + ".lnk"));
        }

        private static void RemoveRegistry()
        {
            Registry.CurrentUser.DeleteSubKeyTree(
                "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\MiLuDeKeyFlow", false);
        }

        private static void RemoveProgramFiles(string installDir, string self)
        {
            if (string.IsNullOrEmpty(installDir) || !Directory.Exists(installDir))
            {
                return;
            }
            string dataDir = Path.Combine(installDir, "data").TrimEnd(Path.DirectorySeparatorChar);
            string[] files = Directory.GetFiles(installDir, "*", SearchOption.AllDirectories);
            for (int i = 0; i < files.Length; i++)
            {
                string file = files[i];
                string lower = file.ToLowerInvariant();
                if (string.Equals(file, self, StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }
                if (lower.StartsWith(dataDir.ToLowerInvariant() + Path.DirectorySeparatorChar)
                    || string.Equals(file, dataDir, StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }
                try
                {
                    File.SetAttributes(file, FileAttributes.Normal);
                    File.Delete(file);
                }
                catch (Exception)
                {
                    // Keep going: an in-use or protected file should not stop the rest.
                }
            }
            string[] dirs = Directory.GetDirectories(installDir, "*", SearchOption.AllDirectories);
            Array.Sort(dirs, delegate(string a, string b) { return b.Length.CompareTo(a.Length); });
            for (int i = 0; i < dirs.Length; i++)
            {
                string dir = dirs[i];
                if (string.Equals(dir, dataDir, StringComparison.OrdinalIgnoreCase)
                    || dir.ToLowerInvariant().StartsWith(dataDir.ToLowerInvariant() + Path.DirectorySeparatorChar))
                {
                    continue;
                }
                try
                {
                    Directory.Delete(dir, false);
                }
                catch (Exception)
                {
                }
            }
        }

        private static void DeleteFileIfExists(string path)
        {
            try
            {
                if (File.Exists(path))
                {
                    File.Delete(path);
                }
            }
            catch (Exception)
            {
            }
        }

        private static void ScheduleSelfDelete(string self)
        {
            string command = "/c ping 127.0.0.1 -n 2 >nul & del /f /q \"" + self + "\"";
            ProcessStartInfo info = new ProcessStartInfo("cmd.exe", command);
            info.CreateNoWindow = true;
            info.UseShellExecute = false;
            Process.Start(info);
        }
    }
}
