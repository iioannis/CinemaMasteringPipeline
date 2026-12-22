// The dashboard and its workers use the same installed Python interpreter.
using System;
using System.Diagnostics;
using System.IO;
using System.Text;
class Launcher {
    static string Quote(string value) {
        StringBuilder s = new StringBuilder("\"");
        int slashes = 0;
        foreach(char c in value) {
            if(c=='\\') { slashes++; continue; }
            if(c=='"') s.Append('\\', slashes+1);
            s.Append('\\',slashes); slashes=0; s.Append(c);
        }
        return s.Append('\\',slashes*2).Append('"').ToString();
    }
    static int Main(string[] args) {
        try {
            string dir=AppDomain.CurrentDomain.BaseDirectory;
            string python=File.ReadAllText(Path.Combine(dir,"python.path")).Trim();
            string script=Path.GetFileNameWithoutExtension(Environment.GetCommandLineArgs()[0]).Equals("CinemaCLI",StringComparison.OrdinalIgnoreCase) ? "cinema.py" : "dashboard.py";
            string command="-u "+Quote(Path.Combine(dir,script));
            foreach(string a in args) command+=" "+Quote(a);
            ProcessStartInfo info=new ProcessStartInfo(python,command);
            info.UseShellExecute=false;
            info.WorkingDirectory=dir;
            using(Process p=Process.Start(info)) {p.WaitForExit();return p.ExitCode;}
        } catch(Exception e) {Console.Error.WriteLine(e.Message);return 1;}
    }
}
