// Spectre Studio launcher. Setup Spectre Studio.cmd compiles this file into
// SpectreStudio.exe with the C# compiler that comes with Windows.
//
//   SpectreStudio.exe                     opens the app (study_app.pyw with the .venv)
//   SpectreStudio.exe --make-shortcuts    makes the Desktop and Start Menu shortcuts
//
// The exe carries our icon and the name "Spectre Studio", so Task Manager and the
// taskbar show those instead of Python.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;

[assembly: AssemblyTitle("Spectre Studio")]
[assembly: AssemblyProduct("Spectre Studio")]
[assembly: AssemblyDescription("Opens the local Spectre Studio app")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

static class SpectreStudio
{
    // Must match APP_ID in study_app.pyw. The taskbar matches the window to the
    // Start Menu shortcut by this ID, and takes the icon and name from the shortcut.
    const string AppId = "SpectreStudio.Desktop";
    const string Title = "Spectre Studio";

    [STAThread]
    static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        try
        {
            if (args.Length > 0 && args[0] == "--make-shortcuts")
            {
                // An optional folder puts one test shortcut there instead.
                if (args.Length > 1)
                    MakeShortcut(root, args[1]);
                else
                {
                    MakeShortcut(root, Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory));
                    MakeShortcut(root, Environment.GetFolderPath(Environment.SpecialFolder.Programs));
                }
                return 0;
            }
            return Launch(root);
        }
        catch (Exception error)
        {
            Notify("Spectre Studio couldn't start.\n\n" + error.Message);
            return 1;
        }
    }

    static int Launch(string root)
    {
        string python = Path.Combine(root, @".venv\Scripts\pythonw.exe");
        string app = Path.Combine(root, "study_app.pyw");
        if (!File.Exists(python) || !File.Exists(app))
        {
            Notify("Spectre Studio can't find study_app.pyw or the .venv.\n\n" +
                   "Keep SpectreStudio.exe in the rag-study folder, then run Setup Spectre Studio again.");
            return 1;
        }
        var info = new ProcessStartInfo(python, "\"" + app + "\"");
        info.WorkingDirectory = root;
        info.UseShellExecute = false;
        // Wait for the app, so Task Manager lists Spectre Studio with Python under it.
        using (Process child = Process.Start(info))
        {
            child.WaitForExit();
            return child.ExitCode;
        }
    }

    static void MakeShortcut(string root, string folder)
    {
        if (string.IsNullOrEmpty(folder))
            throw new InvalidOperationException("Windows did not return a shortcut folder.");
        var link = (IShellLinkW)new ShellLink();
        link.SetPath(Path.Combine(root, "SpectreStudio.exe"));
        link.SetWorkingDirectory(root);
        link.SetIconLocation(Path.Combine(root, "spectre-studio.ico"), 0);
        link.SetDescription("Open the local Spectre Studio app");

        var store = (IPropertyStore)link;
        var key = new PropertyKey { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
        var value = new PropVariant { vt = 31, pointer = Marshal.StringToCoTaskMemUni(AppId) };  // 31: text
        try
        {
            store.SetValue(ref key, ref value);
            store.Commit();
        }
        finally
        {
            Marshal.FreeCoTaskMem(value.pointer);
        }
        ((IPersistFile)link).Save(Path.Combine(folder, Title + ".lnk"), true);
        Marshal.ReleaseComObject(link);
    }

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int MessageBoxW(IntPtr owner, string text, string caption, uint flags);

    static void Notify(string text)
    {
        MessageBoxW(IntPtr.Zero, text, Title, 0x10);
    }

    // Windows shortcut and property interfaces, declared in the order Windows defines them.
    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    class ShellLink { }

    [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellLinkW
    {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder file, int size, IntPtr data, uint flags);
        void GetIDList(out IntPtr list);
        void SetIDList(IntPtr list);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder name, int size);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string name);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder dir, int size);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string dir);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder args, int size);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string args);
        void GetHotkey(out short key);
        void SetHotkey(short key);
        void GetShowCmd(out int show);
        void SetShowCmd(int show);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder path, int size, out int index);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string path, int index);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string path, uint reserved);
        void Resolve(IntPtr window, uint flags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string file);
    }

    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore
    {
        void GetCount(out uint count);
        void GetAt(uint index, out PropertyKey key);
        void GetValue(ref PropertyKey key, IntPtr value);
        void SetValue(ref PropertyKey key, ref PropVariant value);
        void Commit();
    }

    [StructLayout(LayoutKind.Sequential, Pack = 4)]
    struct PropertyKey
    {
        public Guid fmtid;
        public uint pid;
    }

    [StructLayout(LayoutKind.Explicit)]
    struct PropVariant
    {
        [FieldOffset(0)] public ushort vt;
        [FieldOffset(8)] public IntPtr pointer;
        [FieldOffset(16)] IntPtr unused;  // Pads the struct to Windows' size.
    }
}
