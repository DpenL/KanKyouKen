// Reference receiver for the breath bridge (docs/PROTOCOL.md, v1). UNTESTED: written without
// a Unity project at hand. It is meant as a starting point for the game-side integration.
//
// Usage: add to a GameObject, run `python scripts/serve.py --source fake`, press Play.
//   receiver.OnPhase += e => ...;                           // inhale/exhale/none changes
//   receiver.OnBreath += e => ...;                          // one per completed cycle
//   var ph = receiver.PhaseAt(BreathReceiver.NowUnix());    // what covered a moment, e.g. a strike
//   receiver.SendExpect("exhale");                          // only if the game runs a pacer
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using UnityEngine;

public class BreathReceiver : MonoBehaviour
{
    [Serializable]
    public class Msg
    {
        public int v; public int seq; public string type; public double wall; public double t; public double t_wall;
        public string phase; public string prev; public double prev_duration; public string raw; public double phase_elapsed;
        public float[] p; public float level_db;
        public double inhale_s; public double exhale_s; public double cycle_s; public double rate_bpm;
    }

    public int listenPort = 9763;
    public int bridgePort = 9764;
    [Tooltip("Where serve.py runs. 127.0.0.1 when the game runs on the same PC (PC VR / Link); "
           + "the PC's LAN IP for a standalone headset build.")]
    public string bridgeHost = "127.0.0.1";
    [Tooltip("Accept packets from other machines (standalone headset: serve.py runs on a PC).")]
    public bool listenOnAllInterfaces = false;
    public double historySeconds = 30;

    public event Action<Msg> OnPhase, OnBreath, OnFrame;
    public Msg LastFrame { get; private set; }
    public int LostMessages { get; private set; }

    readonly ConcurrentQueue<Msg> _queue = new ConcurrentQueue<Msg>();
    readonly List<Msg> _phaseHistory = new List<Msg>();   // confirmed phase changes, by t_wall
    UdpClient _rx, _tx;
    Thread _thread;
    volatile bool _running;
    int _lastSeq;

    public static double NowUnix() => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;

    void OnEnable()
    {
        _rx = new UdpClient(new IPEndPoint(listenOnAllInterfaces ? IPAddress.Any : IPAddress.Loopback, listenPort));
        _tx = new UdpClient();
        _running = true;
        _thread = new Thread(ReceiveLoop) { IsBackground = true };
        _thread.Start();
    }

    void OnDisable()
    {
        _running = false;
        _rx?.Close(); _tx?.Close();
        _thread?.Join(200);
    }

    void ReceiveLoop()
    {
        var any = new IPEndPoint(IPAddress.Any, 0);
        while (_running)
        {
            try
            {
                var data = _rx.Receive(ref any);
                _queue.Enqueue(JsonUtility.FromJson<Msg>(Encoding.UTF8.GetString(data)));
            }
            catch (SocketException) { if (!_running) return; }
            catch (ObjectDisposedException) { return; }
            catch (ArgumentException) { /* malformed JSON: skip */ }
        }
    }

    void Update()   // dispatch on the main thread
    {
        while (_queue.TryDequeue(out var m))
        {
            if (m.type == "hello") _lastSeq = 0;
            if (_lastSeq > 0 && m.seq > _lastSeq + 1) LostMessages += m.seq - _lastSeq - 1;
            _lastSeq = m.seq;
            switch (m.type)
            {
                case "frame": LastFrame = m; OnFrame?.Invoke(m); break;
                case "phase":
                    _phaseHistory.Add(m);
                    while (_phaseHistory.Count > 1 && m.t_wall - _phaseHistory[1].t_wall > historySeconds)
                        _phaseHistory.RemoveAt(0);
                    OnPhase?.Invoke(m);
                    break;
                case "breath": OnBreath?.Invoke(m); break;
            }
        }
    }

    /// Phase that covered Unix time `unixTime` ("inhale"/"exhale"/"none"), or null if unknown yet.
    /// Events arrive with delay: call this ~0.5-1 s after the moment you ask about.
    public string PhaseAt(double unixTime)
    {
        for (int i = _phaseHistory.Count - 1; i >= 0; i--)
            if (_phaseHistory[i].t_wall <= unixTime) return _phaseHistory[i].phase;
        return null;
    }

    /// Frames reach this Unix time; phase events are final only up to KnownUntil - min_dwell_s (0.2 s).
    public double KnownUntil => LastFrame != null ? LastFrame.t_wall : 0;

    public void SendExpect(string phase)
    {
        var json = phase == null ? "{\"type\":\"expect\",\"phase\":null}" : "{\"type\":\"expect\",\"phase\":\"" + phase + "\"}";
        var bytes = Encoding.UTF8.GetBytes(json);
        _tx.Send(bytes, bytes.Length, new IPEndPoint(IPAddress.Parse(bridgeHost), bridgePort));
    }
}
