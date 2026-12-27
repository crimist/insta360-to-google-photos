"""Read X6 photo metadata and match the overlapping lens rims."""
import re
import struct

import numpy as np


def calibration(data):
    if not data.endswith(b'8db42d694ccc418790edff439fe026bf'):
        raise ValueError('Missing Insta360 trailer')
    pos = len(data) - 72
    records = {}
    for _ in range(16):
        _, tag, length = struct.unpack_from('<BBI', data, pos - 6)
        if length > pos - 6:
            break
        pos -= length + 6
        if tag in (1, 3):
            records[tag] = data[pos:pos + length]
        if len(records) == 2:
            break

    # X6 dual lens offset string. The JPEG has a 16 px border on each side.
    match = re.search(rb'2_((?:-?[0-9.]+_){53}[0-9]+)_', records.get(1, b''))
    if not match:
        raise ValueError('Missing X6 lens parameters')
    params = np.array(match[1].split(b'_'), dtype=float).reshape(2, 27)
    if not (params[:, -3:] == [15488, 7744, 193]).all():
        raise ValueError('Unsupported lens dimensions or field of view')
    lenses = params[:, [0, 1, 3, 4, 11, 12, 13, 14]].copy()
    lenses[:, 2:4] = np.rint(lenses[:, 2:4] + 16)
    expected = [[3880, 3880], [11640, 3880]]
    if (not np.isfinite(lenses).all() or
            np.any(abs(lenses[:, 2:4] - expected) > 80) or
            np.any(abs(lenses[:, 0] - 2.455) > .1) or
            np.any(abs(lenses[:, 1] - 7223) > 250) or
            np.any(abs(lenses[:, 4:]) > 20)):
        raise ValueError('Unrecognized X6 optics')

    # 20-byte samples: timestamp, three accelerometer and three gyro channels.
    imu = records.get(3, b'')
    if imu and len(imu) % 20 == 0:
        samples = np.frombuffer(imu, '<u2').reshape(-1, 10)
        x, y, z = np.median(samples[:, 4:7], axis=0) - 32768
        if 800 < np.linalg.norm([x, y, z]) < 1250:
            return lenses, -np.arctan2(y, np.hypot(x, z)), np.arctan2(z, -x)
    print('No reliable gravity reading, keeping camera orientation')
    return lenses, 0., 0.


def spectrum(patch):
    p = patch.astype(float)
    # Suppress exposure differences and the wrap boundary of the FFT.
    p -= sum(np.roll(p, step, axis) for axis in (0, 1) for step in (-4, 4)) / 4
    p *= np.hanning(256)[:, None] * np.hanning(512)
    return np.fft.rfft2(p / max(np.linalg.norm(p), 1e-8))


def alignment(photo, lenses):
    gray = np.asarray(photo.convert('L'))
    theta = np.arange(12001) * np.pi / 6000
    design = np.column_stack((np.ones_like(theta), np.cos(theta), np.sin(theta)))
    matches = []
    for k in range(0, 12000, 250):
        t = theta[(k + np.arange(-128, 128)) % 12000, None]
        patches = []
        for sign, (_, _, x, y, *_) in zip((1, -1), lenses):
            radius = 3550 + sign * np.arange(-256, 256)
            rows = np.rint(y + radius * np.sin(t)).astype(int)
            cols = np.rint(x + sign * radius * np.cos(t)).astype(int)
            patches.append(spectrum(gray[rows, cols]))
        corr = np.fft.irfft2(patches[0] * patches[1].conj(), s=(256, 512))
        peak = np.unravel_index(corr.argmax(), corr.shape)
        dt, dr = (np.array(peak) + [128, 256]) % [256, 512] - [128, 256]
        if corr[peak] > .12 and abs(dt) < 45 and abs(dr) < 150:
            matches.append((k, dr, dt, corr[peak]))

    # Robust periodic fit fills gaps over featureless sky, snow and nearby hands.
    # Weak X6 prior stabilizes the fit when overlap is visible on just one side.
    prior = np.array([[-20., 0.], [-50., 4.], [20., -7.]])
    if not matches:
        print('No reliable seam matches, using approximate X6 alignment')
        return design @ prior
    k, dr, dt, score = np.array(matches).T
    a = design[k.astype(int)]
    values = np.column_stack((dr, dt))
    fit = prior
    for _ in range(6):
        error = np.linalg.norm((a @ fit - values) / [14, 5], axis=1)
        weights = score / (1 + error**2)
        at = a.T * weights
        fit = np.linalg.solve(at @ a + .12 * np.eye(3), at @ values + .12 * prior)
    shifts = design @ fit
    # Keep trusted local detail near the seam, interpolating across sector edges.
    good = error < 1.5
    if good.any():
        residual = (values - a @ fit)[good]
        for axis in range(2):
            shifts[:, axis] += np.interp(np.arange(12001), k[good],
                                         residual[:, axis], period=12000)
    print(f'{good.sum()}/48 matched seam sectors')
    return np.clip(shifts, [-150, -45], [150, 45])
