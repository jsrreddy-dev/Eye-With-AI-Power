// Eye With AI Power - Unity Editor bridge.
// Drop this file into any Unity project's Assets/Editor folder (Unity 2019.4 or newer, including Unity 6.x).
// It starts a JSON-RPC 2.0 server on 127.0.0.1 so the Eye With AI Power desktop app can inspect and edit the open scene.
// No packages required. Written for C# 7.3 so it compiles on every supported Unity version.
#if UNITY_EDITOR
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEditor;
using UnityEditor.Compilation;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

namespace EyeWithAIPower
{
    /// <summary>Status window (Tools > Eye With AI Power) and the editor entry point.</summary>
    [InitializeOnLoad]
    public class EyeMCPBridge : EditorWindow
    {
        public const string BridgeVersion = "2.2.0";

        static EyeMCPBridge()
        {
            // delayCall: the editor is fully initialized and it runs after every domain reload.
            EditorApplication.delayCall += EyeBridgeServer.Boot;
        }

        [MenuItem("Tools/Eye With AI Power/Bridge Status")]
        public static void ShowWindow()
        {
            var window = GetWindow<EyeMCPBridge>("Eye AI Bridge");
            window.minSize = new Vector2(360, 220);
        }

        [MenuItem("Tools/Eye With AI Power/Restart Bridge")]
        public static void RestartFromMenu()
        {
            EyeBridgeServer.Stop();
            EyeBridgeServer.Start();
        }

        private void OnInspectorUpdate() { Repaint(); }

        private void OnGUI()
        {
            GUILayout.Label("Eye With AI Power - Unity Bridge v" + BridgeVersion, EditorStyles.boldLabel);
            EditorGUILayout.Space();
            EditorGUILayout.HelpBox(
                EyeBridgeServer.IsRunning
                    ? "Listening on http://127.0.0.1:" + EyeBridgeServer.Port + "/mcp\nOnly programs on this computer can connect."
                    : "Bridge stopped. " + EyeBridgeServer.LastError,
                EyeBridgeServer.IsRunning ? MessageType.Info : MessageType.Warning);
            EditorGUILayout.LabelField("Requests handled", EyeBridgeServer.RequestCount.ToString());
            EditorGUILayout.LabelField("Last request", EyeBridgeServer.LastMethod);
            EditorGUILayout.Space();
            GUILayout.BeginHorizontal();
            if (GUILayout.Button(EyeBridgeServer.IsRunning ? "Restart" : "Start", GUILayout.Height(26)))
            {
                EyeBridgeServer.Stop();
                EyeBridgeServer.Start();
            }
            GUI.enabled = EyeBridgeServer.IsRunning;
            if (GUILayout.Button("Stop", GUILayout.Height(26))) EyeBridgeServer.Stop();
            GUI.enabled = true;
            GUILayout.EndHorizontal();
        }
    }

    /// <summary>Thrown by tools to report a clean, user-readable failure.</summary>
    public class BridgeException : Exception
    {
        public BridgeException(string message) : base(message) { }
    }

    public static class EyeBridgeServer
    {
        private static readonly int[] CandidatePorts = { 8080, 8090, 7890, 8091, 8092, 8093, 8094, 8095 };
        private const string PortPrefKey = "EyeWithAIPower.BridgePort";
        private const int MainThreadTimeoutMs = 30000;

        public static bool IsRunning { get; private set; }
        public static int Port { get; private set; }
        public static string LastError = "";
        public static string LastMethod = "-";
        public static int RequestCount;
        // Refreshed every editor tick so worker threads can read it (the Unity API is main-thread only).
        public static volatile bool IsCompilingCached;

        private static HttpListener listener;
        private static bool booted;
        private static readonly Queue<Action> mainQueue = new Queue<Action>();
        private static readonly object queueLock = new object();
        private static string discoveryFile;

        public static void Boot()
        {
            if (booted) return;
            booted = true;
            EditorApplication.update += DrainMainQueue;
            AssemblyReloadEvents.beforeAssemblyReload += Stop;
            EditorApplication.quitting += Stop;
            ConsoleCapture.Install();
            Start();
        }

        public static void Start()
        {
            if (IsRunning) return;
            int preferred = EditorPrefs.GetInt(PortPrefKey, CandidatePorts[0]);
            var ports = new List<int> { preferred };
            ports.AddRange(CandidatePorts.Where(p => p != preferred));
            foreach (int port in ports)
            {
                var candidate = new HttpListener();
                try
                {
                    candidate.Prefixes.Add("http://127.0.0.1:" + port + "/");
                    candidate.Prefixes.Add("http://localhost:" + port + "/");
                    candidate.Start();
                }
                catch (Exception ex)
                {
                    LastError = "Port " + port + " busy: " + ex.Message;
                    try { candidate.Close(); } catch { }
                    continue;
                }
                listener = candidate;
                Port = port;
                IsRunning = true;
                LastError = "";
                EditorPrefs.SetInt(PortPrefKey, port);
                WriteDiscoveryFile();
                var l = listener;
                Task.Run(() => ListenLoop(l));
                Debug.Log("[EyeWithAIPower] Bridge listening on http://127.0.0.1:" + port + "/mcp");
                return;
            }
            Debug.LogWarning("[EyeWithAIPower] Could not start the bridge: every candidate port is in use. " + LastError);
        }

        public static void Stop()
        {
            if (!IsRunning) return;
            IsRunning = false;
            try { listener.Stop(); listener.Close(); } catch { }
            listener = null;
            try { if (discoveryFile != null && File.Exists(discoveryFile)) File.Delete(discoveryFile); } catch { }
        }

        // The desktop app reads these files to find every running editor, whatever port it got.
        private static void WriteDiscoveryFile()
        {
            try
            {
                string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "EyeWithAIPower", "unity");
                Directory.CreateDirectory(dir);
                int pid = System.Diagnostics.Process.GetCurrentProcess().Id;
                discoveryFile = Path.Combine(dir, pid + ".json");
                var info = new Dictionary<string, object>
                {
                    { "pid", pid },
                    { "port", Port },
                    { "projectPath", Path.GetDirectoryName(Application.dataPath) },
                    { "projectName", Application.productName },
                    { "unityVersion", Application.unityVersion },
                    { "bridgeVersion", EyeMCPBridge.BridgeVersion },
                };
                File.WriteAllText(discoveryFile, MiniJson.Serialize(info));
            }
            catch (Exception ex)
            {
                Debug.LogWarning("[EyeWithAIPower] Could not write discovery file: " + ex.Message);
            }
        }

        private static async Task ListenLoop(HttpListener l)
        {
            while (l.IsListening)
            {
                HttpListenerContext ctx;
                try { ctx = await l.GetContextAsync(); }
                catch { break; } // listener stopped
                var c = ctx;
                var _ = Task.Run(() => Handle(c));
            }
        }

        private static async Task Handle(HttpListenerContext ctx)
        {
            var req = ctx.Request;
            var res = ctx.Response;
            string body;
            int status = 200;
            try
            {
                // Browsers always send Origin; the desktop app never does. Refusing it stops
                // websites open in the user's browser from driving the editor.
                if (!string.IsNullOrEmpty(req.Headers["Origin"]))
                {
                    status = 403;
                    body = MakeError(null, -32000, "Cross-origin requests are not allowed");
                }
                else if (req.HttpMethod == "GET")
                {
                    body = MiniJson.Serialize(await RunOnMainThread(() => Tools.Info(new Dictionary<string, object>())));
                }
                else if (req.HttpMethod == "POST")
                {
                    string text;
                    using (var reader = new StreamReader(req.InputStream, Encoding.UTF8)) text = await reader.ReadToEndAsync();
                    body = await Dispatch(text);
                }
                else
                {
                    status = 405;
                    body = MakeError(null, -32600, "Use POST");
                }
            }
            catch (Exception ex)
            {
                status = 500;
                body = MakeError(null, -32603, ex.Message);
            }
            try
            {
                byte[] bytes = Encoding.UTF8.GetBytes(body);
                res.StatusCode = status;
                res.ContentType = "application/json; charset=utf-8";
                res.ContentLength64 = bytes.Length;
                await res.OutputStream.WriteAsync(bytes, 0, bytes.Length);
                res.Close();
            }
            catch { }
        }

        private static async Task<string> Dispatch(string json)
        {
            object id = null;
            Dictionary<string, object> request;
            try { request = MiniJson.Deserialize(json) as Dictionary<string, object>; }
            catch (Exception ex) { return MakeError(null, -32700, "Parse error: " + ex.Message); }
            if (request == null) return MakeError(null, -32600, "Invalid request");

            request.TryGetValue("id", out id);
            object methodObj;
            string method = request.TryGetValue("method", out methodObj) ? methodObj as string : null;
            if (string.IsNullOrEmpty(method)) return MakeError(id, -32600, "Missing method");

            object paramsObj;
            var p = (request.TryGetValue("params", out paramsObj) ? paramsObj as Dictionary<string, object> : null)
                    ?? new Dictionary<string, object>();

            Interlocked.Increment(ref RequestCount);
            LastMethod = method;

            Func<Dictionary<string, object>, object> tool;
            if (!Tools.Registry.TryGetValue(method, out tool))
                return MakeError(id, -32601, "Unknown method '" + method + "'. Call tools/list for the available tools.");

            try
            {
                object result = Tools.ThreadSafe.Contains(method) ? tool(p) : await RunOnMainThread(() => tool(p));
                return "{\"jsonrpc\":\"2.0\",\"id\":" + MiniJson.Serialize(id) + ",\"result\":" + MiniJson.Serialize(result) + "}";
            }
            catch (BridgeException ex)
            {
                return MakeError(id, -32001, ex.Message);
            }
            catch (Exception ex)
            {
                var inner = ex is TargetInvocationException && ex.InnerException != null ? ex.InnerException : ex;
                return MakeError(id, -32603, inner.GetType().Name + ": " + inner.Message);
            }
        }

        private static string MakeError(object id, int code, string message)
        {
            return "{\"jsonrpc\":\"2.0\",\"id\":" + MiniJson.Serialize(id) + ",\"error\":{\"code\":" + code
                   + ",\"message\":" + MiniJson.Serialize(message) + "}}";
        }

        private static Task<T> RunOnMainThread<T>(Func<T> func)
        {
            var tcs = new TaskCompletionSource<T>();
            lock (queueLock)
            {
                mainQueue.Enqueue(() =>
                {
                    try { tcs.TrySetResult(func()); }
                    catch (Exception ex) { tcs.TrySetException(ex); }
                });
            }
            return WithTimeout(tcs.Task);
        }

        private static async Task<T> WithTimeout<T>(Task<T> task)
        {
            var winner = await Task.WhenAny(task, Task.Delay(MainThreadTimeoutMs));
            if (winner != task)
                throw new BridgeException("Unity's main thread did not respond within 30s (is a modal dialog open, or is Unity compiling?)");
            return await task;
        }

        private static void DrainMainQueue()
        {
            IsCompilingCached = EditorApplication.isCompiling;
            // Run outside the lock so a tool can't deadlock the server thread.
            while (true)
            {
                Action next;
                lock (queueLock)
                {
                    if (mainQueue.Count == 0) return;
                    next = mainQueue.Dequeue();
                }
                next();
            }
        }
    }

    /// <summary>Keeps a ring buffer of console messages and the latest compiler errors.</summary>
    public static class ConsoleCapture
    {
        private const int MaxEntries = 300;
        private static readonly List<Dictionary<string, object>> entries = new List<Dictionary<string, object>>();
        private static readonly List<Dictionary<string, object>> compileErrors = new List<Dictionary<string, object>>();
        private static long nextId = 1;
        private static bool installed;

        public static void Install()
        {
            if (installed) return;
            installed = true;
            Application.logMessageReceivedThreaded += OnLog;
            CompilationPipeline.assemblyCompilationFinished += OnAssemblyCompiled;
            CompilationPipeline.compilationStarted += _ => { lock (compileErrors) compileErrors.Clear(); };
        }

        private static void OnLog(string condition, string stackTrace, LogType type)
        {
            lock (entries)
            {
                entries.Add(new Dictionary<string, object>
                {
                    { "id", nextId++ },
                    { "type", type.ToString() },
                    { "message", condition },
                    { "stackTrace", stackTrace != null && stackTrace.Length > 2000 ? stackTrace.Substring(0, 2000) : stackTrace },
                    { "time", DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture) },
                });
                if (entries.Count > MaxEntries) entries.RemoveAt(0);
            }
        }

        private static void OnAssemblyCompiled(string assembly, CompilerMessage[] messages)
        {
            lock (compileErrors)
            {
                foreach (var m in messages)
                {
                    if (m.type != CompilerMessageType.Error) continue;
                    compileErrors.Add(new Dictionary<string, object>
                    {
                        { "file", m.file }, { "line", m.line }, { "message", m.message }
                    });
                }
            }
        }

        public static object Read(long sinceId, int limit, bool errorsOnly)
        {
            List<Dictionary<string, object>> list;
            lock (entries)
            {
                list = entries.Where(e => (long)e["id"] > sinceId
                                          && (!errorsOnly || (string)e["type"] != "Log" && (string)e["type"] != "Warning"))
                              .ToList();
            }
            if (list.Count > limit) list = list.Skip(list.Count - limit).ToList();
            List<Dictionary<string, object>> errors;
            lock (compileErrors) errors = compileErrors.ToList();
            return new Dictionary<string, object>
            {
                { "logs", list },
                { "compileErrors", errors },
                { "lastId", nextId - 1 },
                { "isCompiling", EyeBridgeServer.IsCompilingCached },
            };
        }

        public static void Clear()
        {
            lock (entries) entries.Clear();
        }
    }

    public static class Tools
    {
        public static readonly Dictionary<string, Func<Dictionary<string, object>, object>> Registry =
            new Dictionary<string, Func<Dictionary<string, object>, object>>
            {
                { "ping", Info },
                { "Unity_GetProjectVersion", Info },
                { "Unity_GetHierarchy", GetHierarchy },
                { "Unity_FindObjects", FindObjects },
                { "Unity_GetObject", GetObject },
                { "Unity_CreateGameObject", CreateGameObject },
                { "Unity_SetTransform", SetTransform },
                { "Unity_DeleteObject", DeleteObject },
                { "Unity_ModifyComponent", ModifyComponent },
                { "Unity_SetMaterialColor", SetMaterialColor },
                { "Unity_AddUIElement", AddUIElement },
                { "Unity_ReadConsoleLogs", ReadConsoleLogs },
                { "Unity_ClearConsole", ClearConsole },
                { "Unity_CaptureActiveView", CaptureView },
                { "Unity_SetPlayMode", SetPlayMode },
                { "Unity_SaveScene", SaveScene },
                { "Unity_OpenScene", OpenScene },
                { "Unity_NewScene", NewScene },
                { "Unity_SelectObject", SelectObject },
                { "Unity_ExecuteMenuItem", ExecuteMenuItem },
                { "Unity_CreateScript", CreateScript },
                { "Unity_RefreshAssets", RefreshAssets },
                { "Unity_Undo", UndoLast },
                { "Unity_MarkUndoPoint", MarkUndoPoint },
                { "Unity_RevertToUndoPoint", RevertToUndoPoint },
                { "tools/list", ListTools },
            };

        // Safe to run off the main thread (no Unity API calls).
        public static readonly HashSet<string> ThreadSafe = new HashSet<string> { "Unity_ReadConsoleLogs", "tools/list" };

        private static readonly Dictionary<string, string> Descriptions = new Dictionary<string, string>
        {
            { "Unity_GetProjectVersion", "Unity version, project, active scene, play mode and compile state" },
            { "Unity_GetHierarchy", "GameObject tree of the open scenes (maxDepth, includeComponents)" },
            { "Unity_FindObjects", "Find objects by nameContains, tag or component" },
            { "Unity_GetObject", "Transform, components and serialized properties of one object" },
            { "Unity_CreateGameObject", "Create a primitive or empty GameObject (name, primitiveType, position, rotation, scale, parent, color)" },
            { "Unity_SetTransform", "Move, rotate, scale, rename, re-parent or (de)activate an object" },
            { "Unity_DeleteObject", "Delete an object (undoable)" },
            { "Unity_ModifyComponent", "Add, remove or configure any component; properties sets serialized fields by name" },
            { "Unity_SetMaterialColor", "Give an object's renderer a new material color" },
            { "Unity_AddUIElement", "Add uGUI elements: Text, Button, Image, Panel, Slider, Toggle, InputField, Dropdown" },
            { "Unity_ReadConsoleLogs", "Recent console messages and compiler errors (sinceId, limit, errorsOnly)" },
            { "Unity_ClearConsole", "Clear the bridge's log buffer" },
            { "Unity_CaptureActiveView", "Render the Scene or Game camera to a base64 JPEG (view: scene/game, maxSize). Screen-space overlay UI is not included" },
            { "Unity_SetPlayMode", "Enter or exit Play Mode, or pause" },
            { "Unity_SaveScene", "Save the active scene (path for untitled scenes)" },
            { "Unity_OpenScene", "Open a scene asset by path" },
            { "Unity_NewScene", "Create a new scene (empty or default objects)" },
            { "Unity_SelectObject", "Select and frame an object in the editor" },
            { "Unity_ExecuteMenuItem", "Run an editor menu command by path" },
            { "Unity_CreateScript", "Write a C# script under Assets and recompile" },
            { "Unity_RefreshAssets", "Re-import changed assets" },
            { "Unity_Undo", "Undo the last editor action" },
        };

        // ---------- helpers ----------

        private static string Str(Dictionary<string, object> p, string key, string def = null)
        {
            object v;
            if (!p.TryGetValue(key, out v) || v == null) return def;
            return Convert.ToString(v, CultureInfo.InvariantCulture);
        }

        private static float? Num(Dictionary<string, object> p, string key)
        {
            object v;
            if (!p.TryGetValue(key, out v) || v == null) return null;
            try { return Convert.ToSingle(v, CultureInfo.InvariantCulture); } catch { return null; }
        }

        private static bool? Bool(Dictionary<string, object> p, string key)
        {
            object v;
            if (!p.TryGetValue(key, out v) || v == null) return null;
            if (v is bool) return (bool)v;
            var s = Convert.ToString(v, CultureInfo.InvariantCulture).ToLowerInvariant();
            return s == "true" || s == "1" || s == "yes";
        }

        private static float[] Floats(object v)
        {
            var list = v as IList;
            if (list != null) return list.Cast<object>().Select(x => Convert.ToSingle(x, CultureInfo.InvariantCulture)).ToArray();
            var d = v as Dictionary<string, object>;
            if (d != null)
            {
                var keys = new[] { "x", "y", "z", "w", "r", "g", "b", "a" };
                return keys.Where(d.ContainsKey).Select(k => Convert.ToSingle(d[k], CultureInfo.InvariantCulture)).ToArray();
            }
            return null;
        }

        private static Vector3? Vec3(Dictionary<string, object> p, string key)
        {
            object v;
            if (!p.TryGetValue(key, out v) || v == null) return null;
            var f = Floats(v);
            if (f == null || f.Length == 0) return null;
            if (f.Length == 1) return Vector3.one * f[0];
            return new Vector3(f[0], f.Length > 1 ? f[1] : 0, f.Length > 2 ? f[2] : 0);
        }

        private static Color? ColorOf(object v)
        {
            if (v == null) return null;
            var s = v as string;
            if (s != null)
            {
                Color c;
                if (ColorUtility.TryParseHtmlString(s.StartsWith("#") ? s : "#" + s, out c) || ColorUtility.TryParseHtmlString(s, out c)) return c;
                throw new BridgeException("Unknown color '" + s + "'. Use [r,g,b(,a)] in 0-1 or a hex string.");
            }
            var f = Floats(v);
            if (f == null || f.Length < 3) return null;
            bool bytes = f.Take(3).Any(x => x > 1f); // accept 0-255 too
            float k = bytes ? 1f / 255f : 1f;
            return new Color(f[0] * k, f[1] * k, f[2] * k, f.Length > 3 ? f[3] * (bytes && f[3] > 1f ? k : 1f) : 1f);
        }

        private static List<object> V(Vector3 v) { return new List<object> { Round(v.x), Round(v.y), Round(v.z) }; }
        private static double Round(float f) { return Math.Round(f, 4); }

        private static IEnumerable<GameObject> AllObjects()
        {
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                var scene = SceneManager.GetSceneAt(i);
                if (!scene.isLoaded) continue;
                foreach (var root in scene.GetRootGameObjects())
                    foreach (var t in root.GetComponentsInChildren<Transform>(true))
                        yield return t.gameObject;
            }
        }

        private static string PathOf(GameObject go)
        {
            var parts = new List<string>();
            for (var t = go.transform; t != null; t = t.parent) parts.Add(t.name);
            parts.Reverse();
            return string.Join("/", parts.ToArray());
        }

        /// <summary>Finds by hierarchy path ("Parent/Child") or by name, including inactive objects.</summary>
        private static GameObject FindTarget(Dictionary<string, object> p, bool required = true)
        {
            string target = Str(p, "target") ?? Str(p, "targetName") ?? Str(p, "path") ?? Str(p, "name");
            if (string.IsNullOrEmpty(target))
            {
                if (!required) return null;
                throw new BridgeException("Missing 'target' (object name or hierarchy path)");
            }
            var all = AllObjects().ToList();
            var match = all.FirstOrDefault(g => PathOf(g) == target)
                        ?? all.FirstOrDefault(g => g.name == target)
                        ?? all.FirstOrDefault(g => string.Equals(g.name, target, StringComparison.OrdinalIgnoreCase));
            if (match == null && required)
            {
                var similar = all.Where(g => g.name.IndexOf(target, StringComparison.OrdinalIgnoreCase) >= 0)
                                 .Take(5).Select(PathOf).ToArray();
                throw new BridgeException("No GameObject named '" + target + "'"
                    + (similar.Length > 0 ? ". Similar: " + string.Join(", ", similar) : ". Call Unity_GetHierarchy to see what exists."));
            }
            return match;
        }

        private static readonly Dictionary<string, Type> typeCache = new Dictionary<string, Type>();

        private static Type FindType(string name, Type mustDeriveFrom = null)
        {
            if (string.IsNullOrEmpty(name)) return null;
            Type cached;
            string cacheKey = name + "|" + (mustDeriveFrom != null ? mustDeriveFrom.Name : "");
            if (typeCache.TryGetValue(cacheKey, out cached)) return cached;
            Type found = null;
            if (mustDeriveFrom != null)
            {
                // TypeCache only sees loaded, current assemblies (unlike AppDomain.GetAssemblies).
                var candidates = TypeCache.GetTypesDerivedFrom(mustDeriveFrom).Concat(new[] { mustDeriveFrom })
                                          .Where(t => t.FullName == name || t.Name == name).ToList();
                found = candidates.FirstOrDefault(t => t.FullName == name)
                        ?? candidates.FirstOrDefault(t => t.Namespace == "UnityEngine")
                        ?? candidates.FirstOrDefault();
            }
            else
            {
                foreach (var asm in new[] { "UnityEngine.UI", "UnityEngine.CoreModule", "UnityEngine", "Assembly-CSharp", "Assembly-CSharp-Editor" })
                {
                    found = Type.GetType(name + ", " + asm, false);
                    if (found != null) break;
                }
            }
            typeCache[cacheKey] = found;
            return found;
        }

        private static Dictionary<string, object> Ok(string message, params object[] kv)
        {
            var d = new Dictionary<string, object> { { "success", true }, { "message", message } };
            for (int i = 0; i + 1 < kv.Length; i += 2) d[(string)kv[i]] = kv[i + 1];
            return d;
        }

        private static void MarkDirty(GameObject go)
        {
            if (!Application.isPlaying && go != null) EditorSceneManager.MarkSceneDirty(go.scene);
        }

        // ---------- tools ----------

        public static object Info(Dictionary<string, object> p)
        {
            var scene = SceneManager.GetActiveScene();
            string pipeline = "Built-in";
            try
            {
                var prop = typeof(UnityEngine.Rendering.GraphicsSettings).GetProperty("currentRenderPipeline", BindingFlags.Public | BindingFlags.Static)
                           ?? typeof(UnityEngine.Rendering.GraphicsSettings).GetProperty("renderPipelineAsset", BindingFlags.Public | BindingFlags.Static);
                var asset = prop != null ? prop.GetValue(null, null) as Object : null;
                if (asset != null) pipeline = asset.GetType().Name;
            }
            catch { }
            return new Dictionary<string, object>
            {
                { "status", "connected" },
                { "bridgeVersion", EyeMCPBridge.BridgeVersion },
                { "unityVersion", Application.unityVersion },
                { "projectName", Application.productName },
                { "projectPath", Path.GetDirectoryName(Application.dataPath) },
                { "activeScene", string.IsNullOrEmpty(scene.name) ? "Untitled" : scene.name },
                { "scenePath", scene.path },
                { "sceneDirty", scene.isDirty },
                { "isPlaying", EditorApplication.isPlaying },
                { "isPaused", EditorApplication.isPaused },
                { "isCompiling", EditorApplication.isCompiling },
                { "renderPipeline", pipeline },
                { "platform", EditorUserBuildSettings.activeBuildTarget.ToString() },
                { "port", EyeBridgeServer.Port },
            };
        }

        private static object GetHierarchy(Dictionary<string, object> p)
        {
            int maxDepth = (int)(Num(p, "maxDepth") ?? 6);
            bool comps = Bool(p, "includeComponents") ?? true;
            int budget = 2000; // keeps huge scenes from producing megabytes of JSON
            var active = SceneManager.GetActiveScene();
            var activeRoots = new List<object>();
            foreach (var go in active.GetRootGameObjects()) activeRoots.Add(Node(go, 0, maxDepth, comps, ref budget));
            var others = new List<object>();
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                var s = SceneManager.GetSceneAt(i);
                if (!s.isLoaded || s == active) continue;
                var roots = new List<object>();
                foreach (var go in s.GetRootGameObjects()) roots.Add(Node(go, 0, maxDepth, comps, ref budget));
                others.Add(new Dictionary<string, object> { { "name", s.name }, { "path", s.path }, { "rootObjects", roots } });
            }
            return new Dictionary<string, object>
            {
                { "sceneName", active.name },
                { "scenePath", active.path },
                { "rootObjects", activeRoots },
                { "otherLoadedScenes", others },
                { "truncated", budget <= 0 },
            };
        }

        private static Dictionary<string, object> Node(GameObject go, int depth, int maxDepth, bool comps, ref int budget)
        {
            budget--;
            var d = new Dictionary<string, object>
            {
                { "name", go.name },
                { "active", go.activeSelf },
                { "position", V(go.transform.position) },
            };
            if (comps)
                d["components"] = go.GetComponents<Component>().Where(c => c != null && !(c is Transform)).Select(c => (object)c.GetType().Name).ToList();
            if (go.transform.childCount > 0)
            {
                if (depth + 1 >= maxDepth || budget <= 0)
                    d["childCount"] = go.transform.childCount;
                else
                {
                    var children = new List<object>();
                    foreach (Transform child in go.transform) children.Add(Node(child.gameObject, depth + 1, maxDepth, comps, ref budget));
                    d["children"] = children;
                }
            }
            return d;
        }

        private static object FindObjects(Dictionary<string, object> p)
        {
            string nameContains = Str(p, "nameContains");
            string tag = Str(p, "tag");
            Type comp = FindType(Str(p, "component"), typeof(Component));
            if (Str(p, "component") != null && comp == null) throw new BridgeException("Unknown component type '" + Str(p, "component") + "'");
            var hits = AllObjects().Where(g =>
                    (nameContains == null || g.name.IndexOf(nameContains, StringComparison.OrdinalIgnoreCase) >= 0)
                    && (tag == null || g.tag == tag)
                    && (comp == null || g.GetComponent(comp) != null))
                .Take((int)(Num(p, "limit") ?? 100))
                .Select(g => (object)new Dictionary<string, object> { { "path", PathOf(g) }, { "active", g.activeInHierarchy } })
                .ToList();
            return new Dictionary<string, object> { { "count", hits.Count }, { "objects", hits } };
        }

        private static object GetObject(Dictionary<string, object> p)
        {
            var go = FindTarget(p);
            var comps = new List<object>();
            foreach (var c in go.GetComponents<Component>())
            {
                if (c == null) continue;
                var props = new Dictionary<string, object>();
                var so = new SerializedObject(c);
                var it = so.GetIterator();
                int n = 0;
                if (it.NextVisible(true))
                {
                    do
                    {
                        if (it.name == "m_Script") continue;
                        props[it.name] = ReadProperty(it);
                    } while (it.NextVisible(false) && ++n < 40);
                }
                comps.Add(new Dictionary<string, object> { { "type", c.GetType().Name }, { "properties", props } });
            }
            return new Dictionary<string, object>
            {
                { "path", PathOf(go) },
                { "active", go.activeSelf },
                { "tag", go.tag },
                { "layer", LayerMask.LayerToName(go.layer) },
                { "position", V(go.transform.position) },
                { "rotation", V(go.transform.eulerAngles) },
                { "localScale", V(go.transform.localScale) },
                { "components", comps },
            };
        }

        private static object ReadProperty(SerializedProperty sp)
        {
            switch (sp.propertyType)
            {
                case SerializedPropertyType.Integer: return sp.intValue;
                case SerializedPropertyType.Boolean: return sp.boolValue;
                case SerializedPropertyType.Float: return Math.Round(sp.floatValue, 4);
                case SerializedPropertyType.String: return sp.stringValue;
                case SerializedPropertyType.Enum:
                    return sp.enumValueIndex >= 0 && sp.enumValueIndex < sp.enumDisplayNames.Length ? sp.enumDisplayNames[sp.enumValueIndex] : (object)sp.intValue;
                case SerializedPropertyType.Color:
                    var c = sp.colorValue; return new List<object> { Round(c.r), Round(c.g), Round(c.b), Round(c.a) };
                case SerializedPropertyType.Vector2: return new List<object> { Round(sp.vector2Value.x), Round(sp.vector2Value.y) };
                case SerializedPropertyType.Vector3: return V(sp.vector3Value);
                case SerializedPropertyType.Quaternion: return V(sp.quaternionValue.eulerAngles);
                case SerializedPropertyType.ObjectReference:
                    return sp.objectReferenceValue != null ? sp.objectReferenceValue.name + " (" + sp.objectReferenceValue.GetType().Name + ")" : null;
                default: return sp.propertyType.ToString();
            }
        }

        private static object CreateGameObject(Dictionary<string, object> p)
        {
            string kind = Str(p, "primitiveType") ?? Str(p, "primitive") ?? "Empty";
            string assetPath = Str(p, "asset");
            GameObject go;
            PrimitiveType pt;
            if (!string.IsNullOrEmpty(assetPath))
            {
                // A model or prefab from the project, e.g. an FBX exported from Blender.
                var source = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath);
                if (source == null)
                    throw new BridgeException("No model or prefab at '" + assetPath + "'. Use a path like Assets/Models/Chair.fbx and call Unity_RefreshAssets after adding files.");
                go = (GameObject)PrefabUtility.InstantiatePrefab(source);
                kind = source.name;
            }
            else if (kind.Equals("Empty", StringComparison.OrdinalIgnoreCase) || kind.Equals("None", StringComparison.OrdinalIgnoreCase))
                go = new GameObject();
            else if (Enum.TryParse(kind, true, out pt))
                go = GameObject.CreatePrimitive(pt);
            else
                throw new BridgeException("Unknown primitiveType '" + kind + "'. Use Cube, Sphere, Capsule, Cylinder, Plane, Quad or Empty.");

            go.name = Str(p, "name") ?? kind;
            string parentName = Str(p, "parent") ?? Str(p, "parentName");
            if (!string.IsNullOrEmpty(parentName))
                go.transform.SetParent(FindTarget(new Dictionary<string, object> { { "target", parentName } }).transform, false);
            var pos = Vec3(p, "position"); if (pos.HasValue) go.transform.position = pos.Value;
            var rot = Vec3(p, "rotation"); if (rot.HasValue) go.transform.eulerAngles = rot.Value;
            var scl = Vec3(p, "scale"); if (scl.HasValue) go.transform.localScale = scl.Value;

            object colorObj;
            if (p.TryGetValue("color", out colorObj) && colorObj != null) ApplyColor(go, ColorOf(colorObj).Value);

            Undo.RegisterCreatedObjectUndo(go, "Create " + go.name);
            Selection.activeGameObject = go;
            MarkDirty(go);
            return Ok("Created '" + go.name + "'", "name", go.name, "path", PathOf(go), "position", V(go.transform.position));
        }

        private static object SetTransform(Dictionary<string, object> p)
        {
            var go = FindTarget(p);
            Undo.RecordObject(go.transform, "Transform " + go.name);
            bool local = Bool(p, "local") ?? false;
            var pos = Vec3(p, "position"); if (pos.HasValue) { if (local) go.transform.localPosition = pos.Value; else go.transform.position = pos.Value; }
            var rot = Vec3(p, "rotation"); if (rot.HasValue) { if (local) go.transform.localEulerAngles = rot.Value; else go.transform.eulerAngles = rot.Value; }
            var scl = Vec3(p, "scale"); if (scl.HasValue) go.transform.localScale = scl.Value;
            string newName = Str(p, "rename"); if (!string.IsNullOrEmpty(newName)) { Undo.RecordObject(go, "Rename"); go.name = newName; }
            if (p.ContainsKey("parent"))
            {
                string parent = Str(p, "parent");
                var parentGo = string.IsNullOrEmpty(parent) ? null : FindTarget(new Dictionary<string, object> { { "target", parent } });
                Undo.SetTransformParent(go.transform, parentGo != null ? parentGo.transform : null, "Re-parent");
            }
            var active = Bool(p, "active"); if (active.HasValue) { Undo.RecordObject(go, "Set Active"); go.SetActive(active.Value); }
            MarkDirty(go);
            return Ok("Updated '" + go.name + "'", "path", PathOf(go), "position", V(go.transform.position),
                      "rotation", V(go.transform.eulerAngles), "scale", V(go.transform.localScale));
        }

        private static object DeleteObject(Dictionary<string, object> p)
        {
            var go = FindTarget(p);
            string path = PathOf(go);
            var scene = go.scene;
            Undo.DestroyObjectImmediate(go);
            if (!Application.isPlaying) EditorSceneManager.MarkSceneDirty(scene);
            return Ok("Deleted '" + path + "'");
        }

        private static object ModifyComponent(Dictionary<string, object> p)
        {
            var go = FindTarget(p);
            string typeName = Str(p, "componentType") ?? Str(p, "component");
            if (string.IsNullOrEmpty(typeName)) throw new BridgeException("Missing 'componentType'");
            Type type = FindType(typeName, typeof(Component));
            if (type == null) throw new BridgeException("Unknown component type '" + typeName + "'");
            string action = (Str(p, "action") ?? "add").ToLowerInvariant();

            Component comp = go.GetComponent(type);
            if (action == "remove")
            {
                if (comp == null) return Ok("'" + go.name + "' has no " + type.Name);
                Undo.DestroyObjectImmediate(comp);
                MarkDirty(go);
                return Ok("Removed " + type.Name + " from '" + go.name + "'");
            }
            if (comp == null) comp = Undo.AddComponent(go, type);
            if (comp == null) throw new BridgeException("Unity refused to add " + type.Name + " to '" + go.name + "' (conflicting component?)");

            // Convenience shortcuts used by older planners, then generic "properties".
            var props = new Dictionary<string, object>();
            foreach (var key in new[] { "useGravity", "isTrigger", "isKinematic", "mass", "intensity", "range", "color", "type", "enabled" })
            {
                object v;
                if (p.TryGetValue(key, out v) && v != null && !(key == "type" && type != typeof(Light))) props[key] = v;
            }
            object extra;
            if (p.TryGetValue("properties", out extra) && extra is Dictionary<string, object>)
                foreach (var kv in (Dictionary<string, object>)extra) props[kv.Key] = kv.Value;

            var applied = new List<object>();
            var failed = new List<object>();
            foreach (var kv in props)
            {
                string err = SetProperty(comp, kv.Key, kv.Value);
                if (err == null) applied.Add(kv.Key); else failed.Add(kv.Key + ": " + err);
            }
            MarkDirty(go);
            var result = Ok((failed.Count == 0 ? "Configured " : "Partly configured ") + type.Name + " on '" + go.name + "'",
                            "component", type.Name, "applied", applied, "failed", failed);
            if (failed.Count > 0 && applied.Count == 0 && props.Count > 0) result["success"] = false;
            return result;
        }

        private static string SetProperty(Component comp, string name, object value)
        {
            var so = new SerializedObject(comp);
            var sp = so.FindProperty(name)
                     ?? so.FindProperty("m_" + char.ToUpperInvariant(name[0]) + name.Substring(1))
                     ?? so.FindProperty("m_" + name);
            if (sp != null)
            {
                string err = WriteProperty(sp, value);
                if (err != null) return err;
                so.ApplyModifiedProperties();
                return null;
            }
            // Fall back to public C# properties / fields (e.g. Rigidbody.linearDamping).
            var t = comp.GetType();
            var prop = t.GetProperty(name, BindingFlags.Public | BindingFlags.Instance | BindingFlags.IgnoreCase);
            var field = t.GetField(name, BindingFlags.Public | BindingFlags.Instance | BindingFlags.IgnoreCase);
            Type target = prop != null && prop.CanWrite ? prop.PropertyType : field != null ? field.FieldType : null;
            if (target == null) return "no such property";
            try
            {
                object converted = ConvertTo(value, target);
                Undo.RecordObject(comp, "Set " + name);
                if (prop != null && prop.CanWrite) prop.SetValue(comp, converted, null); else field.SetValue(comp, converted);
                EditorUtility.SetDirty(comp);
                return null;
            }
            catch (Exception ex) { return ex.Message; }
        }

        private static object ConvertTo(object value, Type t)
        {
            if (t == typeof(Color)) return ColorOf(value).Value;
            if (t == typeof(Vector3)) { var f = Floats(value); return new Vector3(f[0], f[1], f.Length > 2 ? f[2] : 0); }
            if (t == typeof(Vector2)) { var f = Floats(value); return new Vector2(f[0], f[1]); }
            if (t.IsEnum) return Enum.Parse(t, Convert.ToString(value, CultureInfo.InvariantCulture), true);
            return Convert.ChangeType(value, t, CultureInfo.InvariantCulture);
        }

        private static string WriteProperty(SerializedProperty sp, object value)
        {
            try
            {
                switch (sp.propertyType)
                {
                    case SerializedPropertyType.Integer: sp.intValue = Convert.ToInt32(value, CultureInfo.InvariantCulture); return null;
                    case SerializedPropertyType.Boolean: sp.boolValue = value is bool ? (bool)value : Convert.ToString(value).ToLowerInvariant() == "true"; return null;
                    case SerializedPropertyType.Float: sp.floatValue = Convert.ToSingle(value, CultureInfo.InvariantCulture); return null;
                    case SerializedPropertyType.String: sp.stringValue = Convert.ToString(value, CultureInfo.InvariantCulture); return null;
                    case SerializedPropertyType.Color: sp.colorValue = ColorOf(value).Value; return null;
                    case SerializedPropertyType.Vector2: { var f = Floats(value); sp.vector2Value = new Vector2(f[0], f[1]); return null; }
                    case SerializedPropertyType.Vector3: { var f = Floats(value); sp.vector3Value = new Vector3(f[0], f[1], f[2]); return null; }
                    case SerializedPropertyType.Vector4: { var f = Floats(value); sp.vector4Value = new Vector4(f[0], f[1], f[2], f.Length > 3 ? f[3] : 0); return null; }
                    case SerializedPropertyType.Quaternion: { var f = Floats(value); sp.quaternionValue = Quaternion.Euler(f[0], f[1], f[2]); return null; }
                    case SerializedPropertyType.Enum:
                        {
                            string s = Convert.ToString(value, CultureInfo.InvariantCulture);
                            int idx = Array.FindIndex(sp.enumNames, n => string.Equals(n, s, StringComparison.OrdinalIgnoreCase));
                            if (idx < 0) idx = Array.FindIndex(sp.enumDisplayNames, n => string.Equals(n, s, StringComparison.OrdinalIgnoreCase));
                            int asInt;
                            if (idx < 0 && int.TryParse(s, out asInt)) idx = asInt;
                            if (idx < 0) return "expected one of " + string.Join(", ", sp.enumDisplayNames);
                            sp.enumValueIndex = idx;
                            return null;
                        }
                    case SerializedPropertyType.ObjectReference:
                        {
                            string path = Convert.ToString(value, CultureInfo.InvariantCulture);
                            var asset = AssetDatabase.LoadAssetAtPath<Object>(path);
                            if (asset == null) return "asset not found at '" + path + "'";
                            sp.objectReferenceValue = asset;
                            return null;
                        }
                    default: return "unsupported property type " + sp.propertyType;
                }
            }
            catch (Exception ex) { return ex.Message; }
        }

        private static void ApplyColor(GameObject go, Color color)
        {
            var r = go.GetComponent<Renderer>();
            if (r == null) throw new BridgeException("'" + go.name + "' has no Renderer to color");
            Undo.RecordObject(r, "Set Color");
            // Copy the current material so the shared default material asset is never modified.
            var mat = r.sharedMaterial != null ? new Material(r.sharedMaterial) : new Material(Shader.Find("Standard"));
            mat.name = go.name + "_Mat";
            if (mat.HasProperty("_BaseColor")) mat.SetColor("_BaseColor", color); // URP / HDRP
            if (mat.HasProperty("_Color")) mat.SetColor("_Color", color);         // Built-in
            r.sharedMaterial = mat;
        }

        private static object SetMaterialColor(Dictionary<string, object> p)
        {
            var go = FindTarget(p);
            object c;
            p.TryGetValue("color", out c);
            var color = ColorOf(c);
            if (!color.HasValue) throw new BridgeException("Missing 'color' ([r,g,b(,a)] or hex)");
            ApplyColor(go, color.Value);
            MarkDirty(go);
            return Ok("Colored '" + go.name + "'");
        }

        private static object AddUIElement(Dictionary<string, object> p)
        {
            Type controls = FindType("UnityEngine.UI.DefaultControls");
            if (controls == null)
                throw new BridgeException("This project has no Unity UI (uGUI) package. Install 'Unity UI' (com.unity.ugui) from the Package Manager.");
            string kind = Str(p, "elementType") ?? "Text";
            var canvas = EnsureCanvas();
            EnsureEventSystem();

            Type resType = controls.GetNestedType("Resources");
            object res = Activator.CreateInstance(resType);
            SetField(res, "standard", BuiltinSprite("UI/Skin/UISprite.psd"));
            SetField(res, "background", BuiltinSprite("UI/Skin/Background.psd"));
            SetField(res, "inputField", BuiltinSprite("UI/Skin/InputFieldBackground.psd"));
            SetField(res, "knob", BuiltinSprite("UI/Skin/Knob.psd"));
            SetField(res, "checkmark", BuiltinSprite("UI/Skin/Checkmark.psd"));
            SetField(res, "dropdown", BuiltinSprite("UI/Skin/DropdownArrow.psd"));
            SetField(res, "mask", BuiltinSprite("UI/Skin/UIMask.psd"));

            var create = controls.GetMethod("Create" + kind, BindingFlags.Public | BindingFlags.Static, null, new[] { resType }, null);
            if (create == null)
                throw new BridgeException("Unknown elementType '" + kind + "'. Use Text, Button, Image, RawImage, Panel, Slider, Toggle, InputField, Dropdown, Scrollbar or ScrollView.");
            var go = (GameObject)create.Invoke(null, new[] { res });
            go.name = Str(p, "name") ?? kind;
            go.transform.SetParent(canvas.transform, false);

            var rt = go.GetComponent<RectTransform>();
            var pos = Floats(p.ContainsKey("position") ? p["position"] : null);
            if (pos != null && pos.Length >= 2) rt.anchoredPosition = new Vector2(pos[0], pos[1]);
            var size = Floats(p.ContainsKey("size") ? p["size"] : null);
            if (size != null && size.Length >= 2) rt.sizeDelta = new Vector2(size[0], size[1]);

            Type textType = FindType("UnityEngine.UI.Text", typeof(Component));
            string text = Str(p, "text");
            Object font = DefaultFont();
            foreach (var t in go.GetComponentsInChildren(textType, true))
            {
                if (font != null) textType.GetProperty("font").SetValue(t, font, null);
                if (text != null) textType.GetProperty("text").SetValue(t, text, null);
                var fs = Num(p, "fontSize");
                if (fs.HasValue) textType.GetProperty("fontSize").SetValue(t, (int)fs.Value, null);
                object tc;
                if (p.TryGetValue("textColor", out tc)) textType.GetProperty("color").SetValue(t, ColorOf(tc).Value, null);
                if (text != null) break; // label goes on the first Text only
            }
            object bg;
            if (p.TryGetValue("color", out bg) && bg != null)
            {
                Type graphic = FindType("UnityEngine.UI.Graphic", typeof(Component));
                var g = go.GetComponent(graphic);
                if (g != null) graphic.GetProperty("color").SetValue(g, ColorOf(bg).Value, null);
            }

            Undo.RegisterCreatedObjectUndo(go, "Create UI " + go.name);
            Selection.activeGameObject = go;
            MarkDirty(go);
            return Ok("Added " + kind + " '" + go.name + "'", "path", PathOf(go));
        }

        private static void SetField(object obj, string name, object value)
        {
            var f = obj.GetType().GetField(name);
            if (f != null && value != null) f.SetValue(obj, value);
        }

        private static Sprite BuiltinSprite(string path)
        {
            try { return AssetDatabase.GetBuiltinExtraResource<Sprite>(path); } catch { return null; }
        }

        private static Object DefaultFont()
        {
            Type fontType = FindType("UnityEngine.Font", typeof(Object));
            if (fontType == null) return null;
            foreach (var name in new[] { "LegacyRuntime.ttf", "Arial.ttf" }) // Unity 2022.2+ renamed Arial
            {
                try
                {
                    var f = Resources.GetBuiltinResource(fontType, name);
                    if (f != null) return f;
                }
                catch { }
            }
            return null;
        }

        // Canvas lives in the UI module, which a project can disable, so it is used through reflection.
        private static GameObject EnsureCanvas()
        {
            Type canvasType = FindType("UnityEngine.Canvas", typeof(Component));
            if (canvasType == null) throw new BridgeException("The built-in UI module is disabled in this project");
            var existing = AllObjects().FirstOrDefault(g => g.GetComponent(canvasType) != null && g.scene == SceneManager.GetActiveScene());
            if (existing != null) return existing;
            var go = new GameObject("Canvas", typeof(RectTransform));
            var canvas = go.AddComponent(canvasType);
            go.layer = LayerMask.NameToLayer("UI") >= 0 ? LayerMask.NameToLayer("UI") : 0;
            var renderMode = canvasType.GetProperty("renderMode");
            renderMode.SetValue(canvas, Enum.Parse(renderMode.PropertyType, "ScreenSpaceOverlay"), null);
            var scaler = FindType("UnityEngine.UI.CanvasScaler", typeof(Component));
            if (scaler != null) go.AddComponent(scaler);
            var raycaster = FindType("UnityEngine.UI.GraphicRaycaster", typeof(Component));
            if (raycaster != null) go.AddComponent(raycaster);
            Undo.RegisterCreatedObjectUndo(go, "Create Canvas");
            return go;
        }

        private static void EnsureEventSystem()
        {
            Type es = FindType("UnityEngine.EventSystems.EventSystem", typeof(Component));
            if (es == null || AllObjects().Any(g => g.GetComponent(es) != null)) return;
            var go = new GameObject("EventSystem");
            go.AddComponent(es);
            // Projects using only the new Input System need its UI module; the old one logs errors every frame.
            Type module = FindType("UnityEngine.InputSystem.UI.InputSystemUIInputModule", typeof(Component))
                          ?? FindType("UnityEngine.EventSystems.StandaloneInputModule", typeof(Component));
            if (module != null) go.AddComponent(module);
            Undo.RegisterCreatedObjectUndo(go, "Create EventSystem");
        }

        private static object ReadConsoleLogs(Dictionary<string, object> p)
        {
            long since = (long)(Num(p, "sinceId") ?? 0);
            int limit = (int)(Num(p, "limit") ?? 50);
            return ConsoleCapture.Read(since, limit, Bool(p, "errorsOnly") ?? false);
        }

        private static object ClearConsole(Dictionary<string, object> p)
        {
            ConsoleCapture.Clear();
            return Ok("Log buffer cleared");
        }

        private static object CaptureView(Dictionary<string, object> p)
        {
            string view = (Str(p, "view") ?? "scene").ToLowerInvariant();
            int maxSize = (int)(Num(p, "maxSize") ?? 1024);
            Camera cam;
            int width, height;
            if (view == "game")
            {
                cam = Camera.main ?? AllObjects().Select(g => g.GetComponent<Camera>()).FirstOrDefault(c => c != null && c.isActiveAndEnabled);
                if (cam == null) throw new BridgeException("The scene has no enabled Camera for a Game view capture");
                width = 1280; height = 720;
            }
            else
            {
                var sv = SceneView.lastActiveSceneView;
                if (sv == null || sv.camera == null) throw new BridgeException("No Scene view is open. Open Window > General > Scene.");
                cam = sv.camera;
                width = Mathf.Max(64, (int)sv.position.width);
                height = Mathf.Max(64, (int)sv.position.height);
            }
            float scale = Mathf.Min(1f, (float)maxSize / Mathf.Max(width, height));
            width = Mathf.Max(16, (int)(width * scale));
            height = Mathf.Max(16, (int)(height * scale));

            var rt = RenderTexture.GetTemporary(width, height, 24);
            var prevTarget = cam.targetTexture;
            var prevActive = RenderTexture.active;
            Texture2D tex = null;
            try
            {
                cam.targetTexture = rt;
                cam.Render();
                RenderTexture.active = rt;
                tex = new Texture2D(width, height, TextureFormat.RGB24, false);
                tex.ReadPixels(new Rect(0, 0, width, height), 0, 0);
                tex.Apply();
                string b64 = Convert.ToBase64String(tex.EncodeToJPG(80));
                return new Dictionary<string, object>
                {
                    { "success", true }, { "view", view }, { "width", width }, { "height", height },
                    { "mimeType", "image/jpeg" }, { "imageBase64", b64 },
                };
            }
            finally
            {
                cam.targetTexture = prevTarget;
                RenderTexture.active = prevActive;
                RenderTexture.ReleaseTemporary(rt);
                if (tex != null) Object.DestroyImmediate(tex);
            }
        }

        private static object SetPlayMode(Dictionary<string, object> p)
        {
            var pause = Bool(p, "pause");
            if (pause.HasValue) EditorApplication.isPaused = pause.Value;
            var play = Bool(p, "play");
            if (play.HasValue) EditorApplication.isPlaying = play.Value;
            else if (!pause.HasValue) EditorApplication.isPlaying = !EditorApplication.isPlaying;
            return Ok("Play mode change requested", "willBePlaying", EditorApplication.isPlayingOrWillChangePlaymode,
                      "isPaused", EditorApplication.isPaused);
        }

        private static object SaveScene(Dictionary<string, object> p)
        {
            if (EditorApplication.isPlaying) throw new BridgeException("Exit Play Mode before saving");
            var scene = SceneManager.GetActiveScene();
            string path = Str(p, "path");
            if (string.IsNullOrEmpty(scene.path) && string.IsNullOrEmpty(path))
                path = "Assets/Scenes/" + (string.IsNullOrEmpty(scene.name) ? "NewScene" : scene.name) + ".unity";
            if (!string.IsNullOrEmpty(path))
            {
                if (!path.StartsWith("Assets/")) throw new BridgeException("Scene path must start with Assets/");
                if (!path.EndsWith(".unity")) path += ".unity";
                Directory.CreateDirectory(Path.GetDirectoryName(Path.Combine(Path.GetDirectoryName(Application.dataPath), path)));
            }
            bool ok = string.IsNullOrEmpty(path) ? EditorSceneManager.SaveScene(scene) : EditorSceneManager.SaveScene(scene, path);
            if (!ok) throw new BridgeException("Unity could not save the scene");
            return Ok("Saved scene", "path", SceneManager.GetActiveScene().path);
        }

        private static object OpenScene(Dictionary<string, object> p)
        {
            if (EditorApplication.isPlaying) throw new BridgeException("Exit Play Mode before opening a scene");
            string path = Str(p, "path");
            if (string.IsNullOrEmpty(path) || !File.Exists(Path.Combine(Path.GetDirectoryName(Application.dataPath), path)))
                throw new BridgeException("Scene not found: '" + path + "'");
            if (SceneManager.GetActiveScene().isDirty && !(Bool(p, "discardChanges") ?? false))
                throw new BridgeException("The current scene has unsaved changes. Save it first (Unity_SaveScene) or pass discardChanges=true.");
            EditorSceneManager.OpenScene(path, (Bool(p, "additive") ?? false) ? OpenSceneMode.Additive : OpenSceneMode.Single);
            return Ok("Opened " + path);
        }

        private static object NewScene(Dictionary<string, object> p)
        {
            if (EditorApplication.isPlaying) throw new BridgeException("Exit Play Mode first");
            if (SceneManager.GetActiveScene().isDirty && !(Bool(p, "discardChanges") ?? false))
                throw new BridgeException("The current scene has unsaved changes. Save it first or pass discardChanges=true.");
            bool empty = Bool(p, "empty") ?? false;
            EditorSceneManager.NewScene(empty ? NewSceneSetup.EmptyScene : NewSceneSetup.DefaultGameObjects, NewSceneMode.Single);
            return Ok("Created a new scene");
        }

        private static object SelectObject(Dictionary<string, object> p)
        {
            var go = FindTarget(p);
            Selection.activeGameObject = go;
            if (SceneView.lastActiveSceneView != null) SceneView.lastActiveSceneView.FrameSelected();
            return Ok("Selected '" + PathOf(go) + "'");
        }

        private static object ExecuteMenuItem(Dictionary<string, object> p)
        {
            string path = Str(p, "menuPath") ?? Str(p, "path");
            if (string.IsNullOrEmpty(path)) throw new BridgeException("Missing 'menuPath'");
            if (path.StartsWith("File/Exit") || path.StartsWith("File/Quit")) throw new BridgeException("Refusing to quit the editor");
            if (!EditorApplication.ExecuteMenuItem(path)) throw new BridgeException("Menu item not found or disabled: '" + path + "'");
            return Ok("Ran menu item '" + path + "'");
        }

        private static object CreateScript(Dictionary<string, object> p)
        {
            string path = Str(p, "path");
            string contents = Str(p, "contents") ?? Str(p, "code");
            if (string.IsNullOrEmpty(path) || contents == null) throw new BridgeException("Need 'path' (Assets/...cs) and 'contents'");
            path = path.Replace('\\', '/');
            if (!path.StartsWith("Assets/") || path.Contains("..") || !path.EndsWith(".cs"))
                throw new BridgeException("Script path must be inside Assets/ and end with .cs");
            string full = Path.Combine(Path.GetDirectoryName(Application.dataPath), path);
            bool existed = File.Exists(full);
            if (existed && !(Bool(p, "overwrite") ?? false)) throw new BridgeException(path + " already exists. Pass overwrite=true to replace it.");
            Directory.CreateDirectory(Path.GetDirectoryName(full));
            File.WriteAllText(full, contents, new UTF8Encoding(false));
            AssetDatabase.ImportAsset(path);
            return Ok((existed ? "Updated " : "Created ") + path + ". Unity is compiling; check Unity_ReadConsoleLogs for compileErrors.");
        }

        private static object RefreshAssets(Dictionary<string, object> p)
        {
            AssetDatabase.Refresh();
            return Ok("Assets refreshed", "isCompiling", EditorApplication.isCompiling);
        }

        private static object UndoLast(Dictionary<string, object> p)
        {
            Undo.PerformUndo();
            return Ok("Undid the last action");
        }

        // Used by the app (not offered to the AI): undo everything one request changed.
        private static object MarkUndoPoint(Dictionary<string, object> p)
        {
            Undo.IncrementCurrentGroup();
            Undo.SetCurrentGroupName("Eye With AI Power request");
            return Ok("Undo point set", "group", Undo.GetCurrentGroup(), "scene", SceneManager.GetActiveScene().path);
        }

        private static object RevertToUndoPoint(Dictionary<string, object> p)
        {
            object g;
            if (!p.TryGetValue("group", out g) || g == null) throw new BridgeException("Missing 'group'");
            string scene = Str(p, "scene");
            string active = SceneManager.GetActiveScene().path;
            if (scene != null && scene != active)
                throw new BridgeException("A different scene is open now, so that request's changes can't be undone automatically.");
            Undo.RevertAllDownToGroup(Convert.ToInt32(g));
            return Ok("Undid the request's changes in Unity");
        }

        private static object ListTools(Dictionary<string, object> p)
        {
            return new Dictionary<string, object>
            {
                { "tools", Descriptions.Select(kv => (object)new Dictionary<string, object> { { "name", kv.Key }, { "description", kv.Value } }).ToList() }
            };
        }
    }

    /// <summary>Small JSON reader/writer (JsonUtility can't handle dictionaries, nesting or anonymous types).</summary>
    public static class MiniJson
    {
        public static object Deserialize(string json)
        {
            if (json == null) return null;
            int i = 0;
            object v = ParseValue(json, ref i);
            SkipWs(json, ref i);
            if (i != json.Length) throw new FormatException("Unexpected trailing characters at " + i);
            return v;
        }

        private static void SkipWs(string s, ref int i) { while (i < s.Length && char.IsWhiteSpace(s[i])) i++; }

        private static object ParseValue(string s, ref int i)
        {
            SkipWs(s, ref i);
            if (i >= s.Length) throw new FormatException("Unexpected end of JSON");
            char c = s[i];
            if (c == '{') return ParseObject(s, ref i);
            if (c == '[') return ParseArray(s, ref i);
            if (c == '"') return ParseString(s, ref i);
            if (c == 't' && string.CompareOrdinal(s, i, "true", 0, 4) == 0) { i += 4; return true; }
            if (c == 'f' && string.CompareOrdinal(s, i, "false", 0, 5) == 0) { i += 5; return false; }
            if (c == 'n' && string.CompareOrdinal(s, i, "null", 0, 4) == 0) { i += 4; return null; }
            return ParseNumber(s, ref i);
        }

        private static Dictionary<string, object> ParseObject(string s, ref int i)
        {
            var d = new Dictionary<string, object>();
            i++; // {
            SkipWs(s, ref i);
            if (i < s.Length && s[i] == '}') { i++; return d; }
            while (true)
            {
                SkipWs(s, ref i);
                if (i >= s.Length || s[i] != '"') throw new FormatException("Expected property name at " + i);
                string key = ParseString(s, ref i);
                SkipWs(s, ref i);
                if (i >= s.Length || s[i] != ':') throw new FormatException("Expected ':' at " + i);
                i++;
                d[key] = ParseValue(s, ref i);
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == ',') { i++; continue; }
                if (i < s.Length && s[i] == '}') { i++; return d; }
                throw new FormatException("Expected ',' or '}' at " + i);
            }
        }

        private static List<object> ParseArray(string s, ref int i)
        {
            var list = new List<object>();
            i++; // [
            SkipWs(s, ref i);
            if (i < s.Length && s[i] == ']') { i++; return list; }
            while (true)
            {
                list.Add(ParseValue(s, ref i));
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == ',') { i++; continue; }
                if (i < s.Length && s[i] == ']') { i++; return list; }
                throw new FormatException("Expected ',' or ']' at " + i);
            }
        }

        private static string ParseString(string s, ref int i)
        {
            var sb = new StringBuilder();
            i++; // opening quote
            while (i < s.Length)
            {
                char c = s[i++];
                if (c == '"') return sb.ToString();
                if (c != '\\') { sb.Append(c); continue; }
                if (i >= s.Length) break;
                char e = s[i++];
                switch (e)
                {
                    case '"': sb.Append('"'); break;
                    case '\\': sb.Append('\\'); break;
                    case '/': sb.Append('/'); break;
                    case 'b': sb.Append('\b'); break;
                    case 'f': sb.Append('\f'); break;
                    case 'n': sb.Append('\n'); break;
                    case 'r': sb.Append('\r'); break;
                    case 't': sb.Append('\t'); break;
                    case 'u':
                        if (i + 4 > s.Length) throw new FormatException("Bad \\u escape");
                        sb.Append((char)int.Parse(s.Substring(i, 4), NumberStyles.HexNumber, CultureInfo.InvariantCulture));
                        i += 4;
                        break;
                    default: throw new FormatException("Bad escape \\" + e);
                }
            }
            throw new FormatException("Unterminated string");
        }

        private static object ParseNumber(string s, ref int i)
        {
            int start = i;
            while (i < s.Length && "+-0123456789.eE".IndexOf(s[i]) >= 0) i++;
            string num = s.Substring(start, i - start);
            if (num.Length == 0) throw new FormatException("Unexpected character '" + s[start] + "' at " + start);
            long l;
            if (num.IndexOfAny(new[] { '.', 'e', 'E' }) < 0 && long.TryParse(num, NumberStyles.Integer, CultureInfo.InvariantCulture, out l)) return l;
            return double.Parse(num, NumberStyles.Float, CultureInfo.InvariantCulture);
        }

        public static string Serialize(object value)
        {
            var sb = new StringBuilder();
            Write(sb, value, 0);
            return sb.ToString();
        }

        private static void Write(StringBuilder sb, object v, int depth)
        {
            if (depth > 64) { sb.Append("null"); return; }
            if (v == null) { sb.Append("null"); return; }
            var s = v as string;
            if (s != null) { WriteString(sb, s); return; }
            if (v is bool) { sb.Append((bool)v ? "true" : "false"); return; }
            if (v is float || v is double)
            {
                double d = Convert.ToDouble(v, CultureInfo.InvariantCulture);
                sb.Append(double.IsNaN(d) || double.IsInfinity(d) ? "null" : d.ToString("R", CultureInfo.InvariantCulture));
                return;
            }
            if (v is int || v is long || v is short || v is byte || v is uint || v is ulong || v is decimal)
            {
                sb.Append(Convert.ToString(v, CultureInfo.InvariantCulture));
                return;
            }
            if (v is Enum) { WriteString(sb, v.ToString()); return; }
            if (v is Vector3) { var x = (Vector3)v; Write(sb, new List<object> { x.x, x.y, x.z }, depth + 1); return; }
            if (v is Vector2) { var x = (Vector2)v; Write(sb, new List<object> { x.x, x.y }, depth + 1); return; }
            if (v is Color) { var x = (Color)v; Write(sb, new List<object> { x.r, x.g, x.b, x.a }, depth + 1); return; }
            var dict = v as IDictionary;
            if (dict != null)
            {
                sb.Append('{');
                bool first = true;
                foreach (DictionaryEntry kv in dict)
                {
                    if (!first) sb.Append(',');
                    first = false;
                    WriteString(sb, Convert.ToString(kv.Key, CultureInfo.InvariantCulture));
                    sb.Append(':');
                    Write(sb, kv.Value, depth + 1);
                }
                sb.Append('}');
                return;
            }
            var list = v as IEnumerable;
            if (list != null)
            {
                sb.Append('[');
                bool first = true;
                foreach (var item in list)
                {
                    if (!first) sb.Append(',');
                    first = false;
                    Write(sb, item, depth + 1);
                }
                sb.Append(']');
                return;
            }
            WriteString(sb, v.ToString());
        }

        private static void WriteString(StringBuilder sb, string s)
        {
            sb.Append('"');
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    case '\b': sb.Append("\\b"); break;
                    case '\f': sb.Append("\\f"); break;
                    default:
                        if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
        }
    }
}
#endif
