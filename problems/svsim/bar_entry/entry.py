"""A configurable statevector simulator entry for problems/svsim (used by the demo bots; agents write their own).

{"mode": "textbook"} is replaced by a JSON dict of switches:
  mode    "textbook" (tensordot per gate on a 2x...x2 tensor) | "loop" (one parameter set at a time, reshaped
          vectors) | "batch" (all parameter sets at once, shape (B, 2^n))
  diag    fuse runs of rz/rzz into one phase multiply (accumulate phases, exponentiate once)
  single  complex64 instead of complex128 (faster, but not exact enough: fails the 1e-8 check)
  zcache  precompute each observable's +-1 sign vector once
  lazy    import only numpy's core pieces (shaves start-up)
  skip_random  forget the random Z-strings (a bug: wrong output shape)
"""
import json, sys
P = json.loads('''{"mode": "textbook"}''')
import numpy as np


def run(d):
    n, gates, obs = d["n"], d["gates"], d["observables"]
    S = np.asarray(d["params"], float)
    if P.get("skip_random"):
        obs = [o for o in obs if len(o) <= 2]
    B, N = len(S), 1 << n
    dt = np.complex64 if P.get("single") else np.complex128
    idx = np.arange(N)
    z = [(1 - 2 * ((idx >> q) & 1)).astype(np.int8 if P.get("zcache") else np.int64) for q in range(n)]
    signs = [np.prod([z[q] for q in o], axis=0).astype(float) for o in obs] if P.get("zcache") else None

    def expect(prob):
        if signs is not None:
            return (np.stack(signs) @ prob.T).T if prob.ndim == 2 else np.stack(signs) @ prob
        rows = []
        for pb in (prob if prob.ndim == 2 else prob[None]):
            rows.append([float(pb @ np.prod([z[q] for q in o], axis=0)) for o in obs])
        return np.asarray(rows) if prob.ndim == 2 else np.asarray(rows[0])

    mode = P.get("mode", "batch")
    if mode == "textbook":
        out = []
        for s in S:
            psi = np.zeros([2] * n, dt); psi[(0,) * n] = 1
            for g in gates:
                if g[0] in ("rx", "rz"):
                    t = s[g[2]]; c, si = np.cos(t / 2), np.sin(t / 2)
                    U = np.array([[c, -1j * si], [-1j * si, c]] if g[0] == "rx" else
                                 [[np.exp(-1j * t / 2), 0], [0, np.exp(1j * t / 2)]], dt)
                    ax = n - 1 - g[1]
                    psi = np.moveaxis(np.tensordot(U, psi, axes=([1], [ax])), 0, ax)
                else:
                    t = s[g[3]]
                    U = np.diag(np.exp(-1j * t / 2 * np.array([1, -1, -1, 1]))).astype(dt).reshape(2, 2, 2, 2)
                    a1, a2 = n - 1 - g[1], n - 1 - g[2]
                    psi = np.moveaxis(np.tensordot(U, psi, axes=([2, 3], [a1, a2])), [0, 1], [a1, a2])
            out.append(expect(np.abs(psi.reshape(N)) ** 2))
        return np.asarray(out)

    def apply(psi, th):                       # psi: (b, N); th: (b, P)
        b = len(psi)
        ph = np.zeros((b, N)) if P.get("diag") else None
        for g in gates:
            if g[0] == "rx":
                if ph is not None and ph.any():
                    psi *= np.exp(1j * ph).astype(dt); ph[:] = 0
                q, t = g[1], th[:, g[2]]
                c, s = np.cos(t / 2)[:, None, None].astype(dt), np.sin(t / 2)[:, None, None].astype(dt)
                v = psi.reshape(b, N >> (q + 1), 2, 1 << q)
                a0, a1 = v[:, :, 0, :].copy(), v[:, :, 1, :].copy()
                v[:, :, 0, :] = c * a0 - 1j * s * a1
                v[:, :, 1, :] = -1j * s * a0 + c * a1
            else:
                zz = z[g[1]] if g[0] == "rz" else z[g[1]] * z[g[2]]
                t = th[:, g[2] if g[0] == "rz" else g[3]][:, None]
                if ph is not None:
                    ph -= t / 2 * zz
                else:
                    psi *= np.exp(-1j * t / 2 * zz).astype(dt)
        if ph is not None and ph.any():
            psi *= np.exp(1j * ph).astype(dt)
        return psi

    if mode == "loop":
        out = []
        for s in S:
            psi = np.zeros((1, N), dt); psi[0, 0] = 1
            out.append(expect(np.abs(apply(psi, s[None])[0]) ** 2))
        return np.asarray(out)
    psi = np.zeros((B, N), dt); psi[:, 0] = 1
    return expect(np.abs(apply(psi, S)) ** 2)


if __name__ == "__main__":
    vals = run(json.load(sys.stdin))
    sys.stdout.write(json.dumps({"values": np.asarray(vals, float).tolist()}))
