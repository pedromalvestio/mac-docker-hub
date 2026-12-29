"""Um só `osascript` permanente para as leituras em ciclo (volume, Spotify, Music, browsers).

Cada `osascript` regista-se no macOS como uma aplicação ao arrancar. Lançar vários a cada 2 s
faz com que a lista de apps abertas do sistema falhe por instantes, e outros programas que a
consultam enganam-se: o auxiliar do DisplayLink Manager conclui que a app dele fechou e volta a
abri-la, mostrando a janela. Com um processo permanente só há um registo.

O processo lê pedidos JSON (um por linha) no stdin e responde da mesma forma no stdout. Fecha-se
sozinho quando a app termina (fim do stdin). Se um pedido passar do tempo limite, é morto e o
próximo pedido arranca outro.
"""
import json
import os
import select
import subprocess
import threading
import time

_MAX_CALLS = 3000  # renova o processo de vez em quando (cerca de 1 h), para não acumular memória

_WORKER_JXA = r"""
ObjC.import('Foundation');
(function () {
  var inp = $.NSFileHandle.fileHandleWithStandardInput, out = $.NSFileHandle.fileHandleWithStandardOutput;
  var cache = {};
  function apple(src) {
    var s = cache[src];
    if (!s) { s = $.NSAppleScript.alloc.initWithSource(src); cache[src] = s; }
    var err = $(), d = s.executeAndReturnError(err);
    if (d.isNil()) {
      var m = err.isNil() ? $() : err.objectForKey('NSAppleScriptErrorMessage');
      throw new Error(m.isNil() ? 'erro no AppleScript' : ObjC.unwrap(m));
    }
    var v = d.stringValue;
    return v.isNil() ? '' : ObjC.unwrap(v);
  }
  function handle(line) {
    var r;
    try {
      var q = JSON.parse(line);
      var v = q.lang === 'js' ? (0, eval)(q.src) : apple(q.src);
      r = { ok: true, out: v === null || v === undefined ? '' : String(v) };
    } catch (e) { r = { ok: false, err: String(e && e.message || e) }; }
    out.writeData($(JSON.stringify(r) + '\n').dataUsingEncoding($.NSUTF8StringEncoding));
  }
  var buf = $.NSMutableData.data, nl = $('\n').dataUsingEncoding($.NSUTF8StringEncoding);
  while (true) {
    var d = inp.availableData;
    if (Number(d.length) === 0) return;
    buf.appendData(d);
    while (true) {
      var at = buf.rangeOfDataOptionsRange(nl, 0, $.NSMakeRange(0, buf.length));
      if (Number(at.length) === 0) break;
      var n = Number(at.location);
      var line = $.NSString.alloc.initWithDataEncoding(buf.subdataWithRange($.NSMakeRange(0, n)), $.NSUTF8StringEncoding);
      buf.replaceBytesInRangeWithBytesLength($.NSMakeRange(0, n + 1), null, 0);
      handle(ObjC.unwrap(line));
    }
  }
})();
"""


class ScriptHost:
    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._calls = 0

    def _stop(self):
        p, self._proc = self._proc, None
        if p is None:
            return
        try:
            p.kill()
            p.wait(timeout=2)
        except Exception:
            pass
        for f in (p.stdin, p.stdout):
            try:
                f.close()
            except Exception:
                pass

    def _ensure(self):
        if self._proc is not None and (self._proc.poll() is not None or self._calls >= _MAX_CALLS):
            self._stop()
        if self._proc is None:
            self._proc = subprocess.Popen(["osascript", "-l", "JavaScript", "-e", _WORKER_JXA],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, bufsize=0)
            self._calls = 0
        return self._proc

    def run(self, src, lang="applescript", timeout=3.0):
        """Corre `src` ("applescript" ou "js"). Devolve (ok, saída ou mensagem de erro)."""
        with self._lock:
            try:
                p = self._ensure()
                self._calls += 1
                p.stdin.write((json.dumps({"lang": lang, "src": src}) + "\n").encode("utf-8"))
                fd, data, end = p.stdout.fileno(), b"", time.monotonic() + timeout
                while not data.endswith(b"\n"):
                    left = end - time.monotonic()
                    if left <= 0 or not select.select([fd], [], [], left)[0]:
                        raise TimeoutError("tempo esgotado")
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        raise OSError("o osascript terminou")
                    data += chunk
                r = json.loads(data.decode("utf-8"))
                return (True, r["out"].strip()) if r.get("ok") else (False, r.get("err", ""))
            except Exception as e:
                self._stop()  # uma resposta atrasada não pode ser lida como a do pedido seguinte
                return False, str(e)

    def close(self):
        with self._lock:
            self._stop()


HOST = ScriptHost()
