using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Windows.Forms;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        string workspace = args.Length > 0 ? args[0] : baseDir;

        if (!Directory.Exists(Path.Combine(workspace, "projects")))
        {
            using (var dialog = new FolderBrowserDialog())
            {
                dialog.Description = "选择翻译工作区（包含 projects 目录）";
                if (dialog.ShowDialog() != DialogResult.OK)
                {
                    return;
                }
                workspace = dialog.SelectedPath;
            }
        }

        string script = Path.Combine(baseDir, "scripts", "dashboard_server.py");
        if (!File.Exists(script))
        {
            MessageBox.Show(
                "找不到 scripts\\dashboard_server.py。\n请把 dashboard.exe 放在工作区根目录。",
                "翻译工作台",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return;
        }

        string prefix;
        string python = FindPython(out prefix);
        if (python == null)
        {
            MessageBox.Show(
                "未找到 Python。请先安装 Python 3.10+，并加入 PATH。",
                "翻译工作台",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return;
        }

        int port = FindFreePort();
        string url = "http://127.0.0.1:" + port + "/";

        var startInfo = new ProcessStartInfo
        {
            FileName = python,
            Arguments = prefix + "\"" + script + "\" --workspace \"" + workspace + "\" --port " + port,
            WorkingDirectory = baseDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden
        };

        Process process;
        try
        {
            process = Process.Start(startInfo);
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "启动 Python 失败：\n" + ex.Message,
                "翻译工作台",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return;
        }

        if (WaitForServer(url + "api/health", 15000))
        {
            Process.Start(url);
        }
        else
        {
            try
            {
                if (process != null && !process.HasExited)
                {
                    process.Kill();
                }
            }
            catch
            {
                // ignore
            }
            MessageBox.Show(
                "看板启动失败。\n请确认 Python 可用，或在命令行运行：\n" +
                "python scripts\\dashboard_server.py --workspace .",
                "翻译工作台",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
        }
    }

    private static string FindPython(out string prefix)
    {
        prefix = "";
        string path = Environment.GetEnvironmentVariable("PATH") ?? "";
        string[] dirs = path.Split(';');

        foreach (string name in new[] { "python.exe", "pythonw.exe" })
        {
            foreach (string dir in dirs)
            {
                string trimmed = dir.Trim();
                if (trimmed.Length == 0 || IsWindowsAppsStubDir(trimmed))
                {
                    continue;
                }
                string candidate = Path.Combine(trimmed, name);
                if (IsUsablePython(candidate, ""))
                {
                    return candidate;
                }
            }
        }

        foreach (string dir in dirs)
        {
            string trimmed = dir.Trim();
            if (trimmed.Length == 0 || IsWindowsAppsStubDir(trimmed))
            {
                continue;
            }
            string candidate = Path.Combine(trimmed, "py.exe");
            if (IsUsablePython(candidate, "-3 "))
            {
                prefix = "-3 ";
                return candidate;
            }
        }

        return null;
    }

    private static bool IsWindowsAppsStubDir(string dir)
    {
        string norm = dir.Replace('/', '\\').ToLowerInvariant();
        return norm.Contains("\\microsoft\\windowsapps");
    }

    private static bool IsUsablePython(string exePath, string prefix)
    {
        try
        {
            if (!File.Exists(exePath))
            {
                return false;
            }
            var info = new FileInfo(exePath);
            if (info.Length == 0)
            {
                return false;
            }
            var psi = new ProcessStartInfo
            {
                FileName = exePath,
                Arguments = prefix + "-c \"import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)\"",
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden
            };
            using (var proc = Process.Start(psi))
            {
                if (proc == null || !proc.WaitForExit(3000))
                {
                    return false;
                }
                return proc.ExitCode == 0;
            }
        }
        catch
        {
            return false;
        }
    }

    private static int FindFreePort()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        int port = ((IPEndPoint)listener.LocalEndpoint).Port;
        listener.Stop();
        return port;
    }

    private static bool WaitForServer(string url, int timeoutMs)
    {
        DateTime deadline = DateTime.UtcNow.AddMilliseconds(timeoutMs);
        while (DateTime.UtcNow < deadline)
        {
            try
            {
                var request = (HttpWebRequest)WebRequest.Create(url);
                request.Timeout = 500;
                request.Proxy = null;
                using (var response = (HttpWebResponse)request.GetResponse())
                {
                    if (response.StatusCode == HttpStatusCode.OK)
                    {
                        return true;
                    }
                }
            }
            catch
            {
                // server not ready yet
            }
            Thread.Sleep(200);
        }
        return false;
    }
}
