#if UNITY_EDITOR
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace EyeWithAIPower
{
    /// <summary>
    /// EyeMCPBridge - In-Engine Model Context Protocol (MCP) Bridge for Unity 6.
    /// Provides zero-dependency JSON-RPC 2.0 communication over HTTP/WebSockets
    /// to let "Eye With AI Power" inspect, control, and visually verify the Unity Editor.
    /// </summary>
    [InitializeOnLoad]
    public class EyeMCPBridge : EditorWindow
    {
        public const int DefaultPort = 8080;
        public static int ServerPort = DefaultPort;
        public static bool IsRunning = false;
        public static string LastStatusMessage = "Initialized";
        public static int TotalRequestsProcessed = 0;

        private static HttpListener httpListener;
        private static CancellationTokenSource cts;
        private static readonly Queue<Action> mainThreadQueue = new Queue<Action>();
        private static readonly object queueLock = new object();
        private static readonly List<LogEntry> consoleLogs = new List<LogEntry>();
        private const int MaxLogHistory = 100;

        [Serializable]
        public class LogEntry
        {
            public string condition;
            public string stackTrace;
            public string type;
            public string timestamp;
        }

        static EyeMCPBridge()
        {
            EditorApplication.update += ProcessMainThreadQueue;
            Application.logMessageReceived += HandleLogMessage;
            StartServer(DefaultPort);
        }

        [MenuItem("Tools/Eye With AI Power/MCP Server Status")]
        public static void ShowWindow()
        {
            var window = GetWindow<EyeMCPBridge>("Eye MCP Bridge");
            window.minSize = new Vector2(380, 260);
        }

        private void OnGUI()
        {
            GUILayout.Label("Eye With AI Power - Unity 6 Bridge", EditorStyles.boldLabel);
            EditorGUILayout.Space();

            EditorGUILayout.HelpBox(IsRunning 
                ? $"MCP Bridge Active on ws://localhost:{ServerPort}/mcp and http://localhost:{ServerPort}/mcp" 
                : "MCP Bridge Stopped", 
                IsRunning ? MessageType.Info : MessageType.Warning);

            EditorGUILayout.Space();
            ServerPort = EditorGUILayout.IntField("Port", ServerPort);
            EditorGUILayout.LabelField("Requests Processed:", TotalRequestsProcessed.ToString());
            EditorGUILayout.LabelField("Status:", LastStatusMessage);
            EditorGUILayout.LabelField("Recent Console Logs:", consoleLogs.Count.ToString());

            EditorGUILayout.Space();
            GUILayout.BeginHorizontal();
            if (!IsRunning && GUILayout.Button("Start Server", GUILayout.Height(30)))
            {
                StartServer(ServerPort);
            }
            if (IsRunning && GUILayout.Button("Restart Server", GUILayout.Height(30)))
            {
                StopServer();
                StartServer(ServerPort);
            }
            if (IsRunning && GUILayout.Button("Stop Server", GUILayout.Height(30)))
            {
                StopServer();
            }
            GUILayout.EndHorizontal();
        }

        public static void StartServer(int port)
        {
            if (IsRunning) return;
            try
            {
                ServerPort = port;
                cts = new CancellationTokenSource();
                httpListener = new HttpListener();
                httpListener.Prefixes.Add($"http://localhost:{port}/");
                httpListener.Prefixes.Add($"http://127.0.0.1:{port}/");
                httpListener.Start();
                IsRunning = true;
                LastStatusMessage = $"Listening on port {port}";
                Task.Run(() => ListenLoop(cts.Token));
                Debug.Log($"[EyeWithAIPower] Unity MCP Server started on port {port}");
            }
            catch (Exception ex)
            {
                IsRunning = false;
                LastStatusMessage = $"Error starting server: {ex.Message}";
                Debug.LogWarning($"[EyeWithAIPower] Failed to start MCP listener on port {port}: {ex.Message}");
            }
        }

        public static void StopServer()
        {
            if (!IsRunning) return;
            try
            {
                cts?.Cancel();
                httpListener?.Stop();
                httpListener?.Close();
            }
            catch { }
            finally
            {
                httpListener = null;
                IsRunning = false;
                LastStatusMessage = "Stopped";
                Debug.Log("[EyeWithAIPower] Unity MCP Server stopped");
            }
        }

        private static void HandleLogMessage(string condition, string stackTrace, LogType type)
        {
            lock (consoleLogs)
            {
                if (consoleLogs.Count >= MaxLogHistory)
                {
                    consoleLogs.RemoveAt(0);
                }
                consoleLogs.Add(new LogEntry
                {
                    condition = condition,
                    stackTrace = stackTrace,
                    type = type.ToString(),
                    timestamp = DateTime.UtcNow.ToString("o")
                });
            }
        }

        private static void ProcessMainThreadQueue()
        {
            lock (queueLock)
            {
                while (mainThreadQueue.Count > 0)
                {
                    var action = mainThreadQueue.Dequeue();
                    try
                    {
                        action?.Invoke();
                    }
                    catch (Exception ex)
                    {
                        Debug.LogError($"[EyeWithAIPower] Action error: {ex}");
                    }
                }
            }
        }

        private static Task<T> EnqueueMainThread<T>(Func<T> func)
        {
            var tcs = new TaskCompletionSource<T>();
            lock (queueLock)
            {
                mainThreadQueue.Enqueue(() =>
                {
                    try
                    {
                        var result = func();
                        tcs.SetResult(result);
                    }
                    catch (Exception ex)
                    {
                        tcs.SetException(ex);
                    }
                });
            }
            return tcs.Task;
        }

        private static async Task ListenLoop(CancellationToken token)
        {
            while (!token.IsCancellationRequested && httpListener != null && httpListener.IsListening)
            {
                try
                {
                    var context = await httpListener.GetContextAsync();
                    if (context.Request.IsWebSocketRequest)
                    {
                        _ = HandleWebSocketRequest(context, token);
                    }
                    else
                    {
                        _ = HandleHttpRequest(context);
                    }
                }
                catch (HttpListenerException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    if (!token.IsCancellationRequested)
                    {
                        Debug.LogWarning($"[EyeWithAIPower] Listener error: {ex.Message}");
                    }
                }
            }
        }

        private static async Task HandleWebSocketRequest(HttpListenerContext context, CancellationToken token)
        {
            HttpListenerWebSocketContext wsContext = null;
            try
            {
                wsContext = await context.AcceptWebSocketAsync(subProtocol: null);
            }
            catch (Exception ex)
            {
                context.Response.StatusCode = 500;
                context.Response.Close();
                Debug.LogError($"[EyeWithAIPower] WS Accept error: {ex.Message}");
                return;
            }

            var webSocket = wsContext.WebSocket;
            var buffer = new byte[65536];

            try
            {
                while (webSocket.State == WebSocketState.Open && !token.IsCancellationRequested)
                {
                    using (var ms = new MemoryStream())
                    {
                        WebSocketReceiveResult result;
                        do
                        {
                            result = await webSocket.ReceiveAsync(new ArraySegment<byte>(buffer), token);
                            if (result.MessageType == WebSocketMessageType.Close)
                            {
                                await webSocket.CloseAsync(WebSocketCloseStatus.NormalClosure, "Closing", CancellationToken.None);
                                return;
                            }
                            ms.Write(buffer, 0, result.Count);
                        } while (!result.EndOfMessage);

                        string json = Encoding.UTF8.GetString(ms.ToArray());
                        string response = await DispatchJsonRpc(json);
                        byte[] respBytes = Encoding.UTF8.GetBytes(response);
                        await webSocket.SendAsync(new ArraySegment<byte>(respBytes), WebSocketMessageType.Text, true, CancellationToken.None);
                    }
                }
            }
            catch (Exception ex)
            {
                Debug.Log($"[EyeWithAIPower] WS connection closed: {ex.Message}");
            }
        }

        private static async Task HandleHttpRequest(HttpListenerContext context)
        {
            var req = context.Request;
            var res = context.Response;

            res.Headers.Add("Access-Control-Allow-Origin", "*");
            res.Headers.Add("Access-Control-Allow-Methods", "POST, GET, OPTIONS");
            res.Headers.Add("Access-Control-Allow-Headers", "Content-Type");

            if (req.HttpMethod == "OPTIONS")
            {
                res.StatusCode = 200;
                res.Close();
                return;
            }

            if (req.HttpMethod == "GET")
            {
                string infoJson = await EnqueueMainThread(() => GetProjectVersionData());
                byte[] bytes = Encoding.UTF8.GetBytes(infoJson);
                res.ContentType = "application/json";
                res.ContentLength64 = bytes.Length;
                await res.OutputStream.WriteAsync(bytes, 0, bytes.Length);
                res.Close();
                return;
            }

            if (req.HttpMethod == "POST")
            {
                string body = "";
                using (var reader = new StreamReader(req.InputStream, req.ContentEncoding))
                {
                    body = await reader.ReadToEndAsync();
                }

                string responseJson = await DispatchJsonRpc(body);
                byte[] bytes = Encoding.UTF8.GetBytes(responseJson);
                res.ContentType = "application/json";
                res.ContentLength64 = bytes.Length;
                await res.OutputStream.WriteAsync(bytes, 0, bytes.Length);
                res.Close();
            }
        }

        private static async Task<string> DispatchJsonRpc(string requestJson)
        {
            TotalRequestsProcessed++;
            try
            {
                var req = JsonUtility.FromJson<JsonRpcRequest>(requestJson);
                if (req == null || string.IsNullOrEmpty(req.method))
                {
                    return MakeErrorResponse(null, -32600, "Invalid Request");
                }

                object resultData = null;
                switch (req.method)
                {
                    case "ping":
                    case "Unity_GetProjectVersion":
                        resultData = await EnqueueMainThread(GetProjectVersionDataObj);
                        break;

                    case "Unity_GetHierarchy":
                        resultData = await EnqueueMainThread(GetHierarchyDataObj);
                        break;

                    case "Unity_CreateGameObject":
                        resultData = await EnqueueMainThread(() => CreateGameObjectHandler(requestJson));
                        break;

                    case "Unity_ModifyComponent":
                        resultData = await EnqueueMainThread(() => ModifyComponentHandler(requestJson));
                        break;

                    case "Unity_AddUIElement":
                        resultData = await EnqueueMainThread(() => AddUIElementHandler(requestJson));
                        break;

                    case "Unity_ReadConsoleLogs":
                        resultData = GetConsoleLogsObj();
                        break;

                    case "Unity_CaptureActiveView":
                        resultData = await EnqueueMainThread(CaptureActiveViewObj);
                        break;

                    case "Unity_SetPlayMode":
                        resultData = await EnqueueMainThread(() => SetPlayModeHandler(requestJson));
                        break;

                    case "tools/list":
                        resultData = GetToolsListObj();
                        break;

                    default:
                        return MakeErrorResponse(req.id, -32601, $"Method not found: {req.method}");
                }

                return MakeSuccessResponse(req.id, resultData);
            }
            catch (Exception ex)
            {
                return MakeErrorResponse(null, -32603, $"Internal error: {ex.Message}");
            }
        }

        #region Tool Implementations

        private static string GetProjectVersionData()
        {
            var info = GetProjectVersionDataObj();
            return JsonUtility.ToJson(info);
        }

        [Serializable]
        public class VersionInfo
        {
            public string unityVersion;
            public string activeScene;
            public string projectName;
            public bool isPlaying;
            public string platform;
            public string status;
        }

        private static VersionInfo GetProjectVersionDataObj()
        {
            var scene = SceneManager.GetActiveScene();
            string projName = Path.GetFileName(Path.GetDirectoryName(Application.dataPath));
            return new VersionInfo
            {
                unityVersion = Application.unityVersion,
                activeScene = string.IsNullOrEmpty(scene.name) ? "Untitled" : scene.name,
                projectName = projName,
                isPlaying = EditorApplication.isPlaying,
                platform = Application.platform.ToString(),
                status = "connected"
            };
        }

        [Serializable]
        public class HierarchyNode
        {
            public string name;
            public int instanceID;
            public string tag;
            public int layer;
            public bool active;
            public List<string> components;
            public List<HierarchyNode> children;
        }

        [Serializable]
        public class HierarchyData
        {
            public string sceneName;
            public List<HierarchyNode> rootObjects;
        }

        private static HierarchyData GetHierarchyDataObj()
        {
            var scene = SceneManager.GetActiveScene();
            var roots = scene.GetRootGameObjects();
            var list = new List<HierarchyNode>();
            foreach (var go in roots)
            {
                list.Add(BuildNode(go));
            }
            return new HierarchyData
            {
                sceneName = scene.name,
                rootObjects = list
            };
        }

        private static HierarchyNode BuildNode(GameObject go)
        {
            var comps = new List<string>();
            foreach (var c in go.GetComponents<Component>())
            {
                if (c != null) comps.Add(c.GetType().Name);
            }

            var children = new List<HierarchyNode>();
            for (int i = 0; i < go.transform.childCount; i++)
            {
                children.Add(BuildNode(go.transform.GetChild(i).gameObject));
            }

            return new HierarchyNode
            {
                name = go.name,
                instanceID = go.GetInstanceID(),
                tag = go.tag,
                layer = go.layer,
                active = go.activeSelf,
                components = comps,
                children = children
            };
        }

        [Serializable]
        public class CreateGOPayload
        {
            public string name;
            public string primitiveType; // Cube, Sphere, Capsule, Cylinder, Plane, Empty
            public float[] position;
            public float[] rotation;
            public float[] scale;
            public string parentName;
        }

        private static object CreateGameObjectHandler(string json)
        {
            var req = JsonUtility.FromJson<JsonRpcParamsRequest<CreateGOPayload>>(json);
            var p = req?.@params ?? new CreateGOPayload();

            GameObject go;
            PrimitiveType pt;
            if (!string.IsNullOrEmpty(p.primitiveType) && Enum.TryParse(p.primitiveType, true, out pt))
            {
                go = GameObject.CreatePrimitive(pt);
            }
            else
            {
                go = new GameObject();
            }

            go.name = string.IsNullOrEmpty(p.name) ? "New GameObject" : p.name;

            if (p.position != null && p.position.Length == 3)
                go.transform.position = new Vector3(p.position[0], p.position[1], p.position[2]);
            if (p.rotation != null && p.rotation.Length == 3)
                go.transform.eulerAngles = new Vector3(p.rotation[0], p.rotation[1], p.rotation[2]);
            if (p.scale != null && p.scale.Length == 3)
                go.transform.localScale = new Vector3(p.scale[0], p.scale[1], p.scale[2]);

            if (!string.IsNullOrEmpty(p.parentName))
            {
                var parent = GameObject.Find(p.parentName);
                if (parent != null) go.transform.SetParent(parent.transform);
            }

            Undo.RegisterCreatedObjectUndo(go, "Create " + go.name);
            Selection.activeGameObject = go;

            return new
            {
                success = true,
                name = go.name,
                instanceID = go.GetInstanceID(),
                position = new[] { go.transform.position.x, go.transform.position.y, go.transform.position.z }
            };
        }

        [Serializable]
        public class ModifyCompPayload
        {
            public string targetName;
            public string componentType; // Rigidbody, BoxCollider, Light, etc.
            public string action; // add, remove, configure
            public float[] color; // for Light or Material
            public float intensity;
            public bool useGravity;
            public bool isTrigger;
        }

        private static object ModifyComponentHandler(string json)
        {
            var req = JsonUtility.FromJson<JsonRpcParamsRequest<ModifyCompPayload>>(json);
            var p = req?.@params;
            if (p == null || string.IsNullOrEmpty(p.targetName))
                return new { success = false, message = "Target name required" };

            var go = GameObject.Find(p.targetName);
            if (go == null)
                return new { success = false, message = $"GameObject '{p.targetName}' not found" };

            Undo.RecordObject(go, "Modify Component");

            if (p.componentType == "Rigidbody")
            {
                var rb = go.GetComponent<Rigidbody>() ?? go.AddComponent<Rigidbody>();
                rb.useGravity = p.useGravity;
            }
            else if (p.componentType == "BoxCollider")
            {
                var col = go.GetComponent<BoxCollider>() ?? go.AddComponent<BoxCollider>();
                col.isTrigger = p.isTrigger;
            }
            else if (p.componentType == "Light")
            {
                var light = go.GetComponent<Light>() ?? go.AddComponent<Light>();
                if (p.intensity > 0) light.intensity = p.intensity;
                if (p.color != null && p.color.Length >= 3)
                    light.color = new Color(p.color[0], p.color[1], p.color[2]);
            }
            else
            {
                var type = Type.GetType(p.componentType) ?? Type.GetType("UnityEngine." + p.componentType + ", UnityEngine");
                if (type != null)
                {
                    if (go.GetComponent(type) == null) go.AddComponent(type);
                }
            }

            return new { success = true, target = go.name, component = p.componentType };
        }

        [Serializable]
        public class UIElementPayload
        {
            public string elementType; // Canvas, Text, Button, Image, Slider
            public string name;
            public string text;
            public float[] position;
            public float[] size;
        }

        private static object AddUIElementHandler(string json)
        {
            var req = JsonUtility.FromJson<JsonRpcParamsRequest<UIElementPayload>>(json);
            var p = req?.@params ?? new UIElementPayload();

            Canvas canvas = UnityEngine.Object.FindAnyObjectByType<Canvas>();
            if (canvas == null)
            {
                var canvasGO = new GameObject("Canvas", typeof(Canvas), typeof(UnityEngine.UI.CanvasScaler), typeof(UnityEngine.UI.GraphicRaycaster));
                canvas = canvasGO.GetComponent<Canvas>();
                canvas.renderMode = RenderMode.ScreenSpaceOverlay;
                Undo.RegisterCreatedObjectUndo(canvasGO, "Create Canvas");
            }

            var go = new GameObject(string.IsNullOrEmpty(p.name) ? p.elementType : p.name, typeof(RectTransform));
            go.transform.SetParent(canvas.transform, false);

            var rt = go.GetComponent<RectTransform>();
            if (p.size != null && p.size.Length == 2)
                rt.sizeDelta = new Vector2(p.size[0], p.size[1]);
            if (p.position != null && p.position.Length == 2)
                rt.anchoredPosition = new Vector2(p.position[0], p.position[1]);

            if (p.elementType == "Text" || p.elementType == "TextMeshPro")
            {
                var textComp = go.AddComponent<UnityEngine.UI.Text>();
                textComp.text = string.IsNullOrEmpty(p.text) ? "AI Powered Text" : p.text;
                textComp.alignment = TextAnchor.MiddleCenter;
                textComp.color = Color.white;
            }
            else if (p.elementType == "Button")
            {
                go.AddComponent<UnityEngine.UI.Image>();
                go.AddComponent<UnityEngine.UI.Button>();
                var textObj = new GameObject("Text", typeof(RectTransform), typeof(UnityEngine.UI.Text));
                textObj.transform.SetParent(go.transform, false);
                var t = textObj.GetComponent<UnityEngine.UI.Text>();
                t.text = string.IsNullOrEmpty(p.text) ? "Button" : p.text;
                t.alignment = TextAnchor.MiddleCenter;
                t.color = Color.black;
            }

            Undo.RegisterCreatedObjectUndo(go, "Create UI " + go.name);
            Selection.activeGameObject = go;

            return new { success = true, name = go.name, type = p.elementType };
        }

        private static object GetConsoleLogsObj()
        {
            lock (consoleLogs)
            {
                return new { logs = new List<LogEntry>(consoleLogs) };
            }
        }

        private static object CaptureActiveViewObj()
        {
            var view = EditorWindow.GetWindow<SceneView>(null, false);
            if (view == null || view.camera == null)
            {
                return new { success = false, message = "No active SceneView camera" };
            }

            var cam = view.camera;
            int width = Mathf.Max(1, (int)view.position.width);
            int height = Mathf.Max(1, (int)view.position.height);

            var rt = new RenderTexture(width, height, 24);
            var prevRT = cam.targetTexture;
            cam.targetTexture = rt;
            cam.Render();

            RenderTexture.active = rt;
            var tex = new Texture2D(width, height, TextureFormat.RGB24, false);
            tex.ReadPixels(new Rect(0, 0, width, height), 0, 0);
            tex.Apply();

            cam.targetTexture = prevRT;
            RenderTexture.active = null;
            UnityEngine.Object.DestroyImmediate(rt);

            byte[] bytes = tex.EncodeToPNG();
            UnityEngine.Object.DestroyImmediate(tex);

            string b64 = Convert.ToBase64String(bytes);
            return new { success = true, width, height, imageBase64 = b64 };
        }

        [Serializable]
        public class PlayModePayload { public bool play; }

        private static object SetPlayModeHandler(string json)
        {
            var req = JsonUtility.FromJson<JsonRpcParamsRequest<PlayModePayload>>(json);
            bool target = req?.@params?.play ?? !EditorApplication.isPlaying;
            EditorApplication.isPlaying = target;
            return new { success = true, isPlaying = EditorApplication.isPlaying };
        }

        private static object GetToolsListObj()
        {
            return new
            {
                tools = new[]
                {
                    new { name = "Unity_GetProjectVersion", description = "Get Unity engine version, active scene, project name, and play mode" },
                    new { name = "Unity_GetHierarchy", description = "Fetch the GameObject hierarchy tree for the active scene" },
                    new { name = "Unity_CreateGameObject", description = "Create a primitive or empty GameObject with transform properties" },
                    new { name = "Unity_ModifyComponent", description = "Add or configure components (Rigidbody, BoxCollider, Light, etc.)" },
                    new { name = "Unity_AddUIElement", description = "Add UI Canvas, Text, Button, Image, Slider elements" },
                    new { name = "Unity_ReadConsoleLogs", description = "Fetch recent Unity Editor console logs and exceptions" },
                    new { name = "Unity_CaptureActiveView", description = "Capture the active SceneView into a base64 PNG image" },
                    new { name = "Unity_SetPlayMode", description = "Toggle or set Unity Editor Play Mode" }
                }
            };
        }

        #endregion

        #region JSON-RPC Helpers

        [Serializable]
        private class JsonRpcRequest
        {
            public string jsonrpc;
            public string id;
            public string method;
        }

        [Serializable]
        private class JsonRpcParamsRequest<T>
        {
            public string jsonrpc;
            public string id;
            public string method;
            public T @params;
        }

        private static string MakeSuccessResponse(string id, object result)
        {
            string resJson = JsonUtility.ToJson(result);
            if (string.IsNullOrEmpty(resJson) || resJson == "{}")
            {
                // Fallback for anonymous types
                resJson = SerializeAnonymous(result);
            }
            return $"{{\"jsonrpc\":\"2.0\",\"id\":\"{id}\",\"result\":{resJson}}}";
        }

        private static string MakeErrorResponse(string id, int code, string message)
        {
            return $"{{\"jsonrpc\":\"2.0\",\"id\":\"{id}\",\"error\":{{\"code\":{code},\"message\":\"{EscapeJson(message)}\"}}}}";
        }

        private static string EscapeJson(string s) => s?.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\n", "\\n").Replace("\r", "\\r");

        private static string SerializeAnonymous(object obj)
        {
            if (obj == null) return "null";
            var props = obj.GetType().GetProperties();
            var sb = new StringBuilder("{");
            for (int i = 0; i < props.Length; i++)
            {
                var p = props[i];
                var val = p.GetValue(obj);
                sb.Append($"\"{p.Name}\":");
                if (val is string s) sb.Append($"\"{EscapeJson(s)}\"");
                else if (val is bool b) sb.Append(b ? "true" : "false");
                else if (val is int || val is float || val is double) sb.Append(val);
                else if (val is IEnumerable list && !(val is string))
                {
                    sb.Append("[");
                    bool first = true;
                    foreach (var item in list)
                    {
                        if (!first) sb.Append(",");
                        first = false;
                        sb.Append(item is string str ? $"\"{EscapeJson(str)}\"" : item.ToString());
                    }
                    sb.Append("]");
                }
                else sb.Append($"\"{EscapeJson(val?.ToString() ?? "")}\"");

                if (i < props.Length - 1) sb.Append(",");
            }
            sb.Append("}");
            return sb.ToString();
        }

        #endregion
    }
}
#endif
