#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TipVoxel 1.1: clean HDF5 viewer, exact-coordinate interpolation,
empirical-noise simulation, CLI and Windows Tkinter GUI.

Data are HDF5 Current[y,x,z] in nA and FrequencyShift[y,x,z] in Hz.
All positions are local coordinates in Angstrom; Z is relative, NOT absolute.
The input HDF5 is opened READ ONLY and never changed.
Python 3.9–3.13 recommended, numpy, h5py, scipy, matplotlib; Tkinter for GUI.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
import math
import os
import queue
import sys
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional, Tuple

import h5py
import numpy as np
from scipy.interpolate import PchipInterpolator

# Do NOT import matplotlib.pyplot or tkinter here. CLI PNG uses non-GUI Agg.
from matplotlib import colormaps
from matplotlib.colors import Normalize, ListedColormap, hsv_to_rgb
from matplotlib.figure import Figure
from matplotlib.ticker import FixedLocator, FuncFormatter, MaxNLocator
from matplotlib.backends.backend_agg import FigureCanvasAgg

DEFAULT_FILE = 'CoPc_Current_FrequencyShift_clean.h5'
CHANNELS = ('Current', 'FrequencyShift')
PALETTES = {
    'Favorites': [('Grayscale', 'gray'), ('Copper', 'copper'),
                  ('AFM Hot', 'afmhot'), ('Viridis', 'viridis'),
                  ('Coolwarm', 'coolwarm')],
    'Classic SPM': [('Bone', 'bone'), ('Heat', 'gist_heat')],
    'Scientific': [('Plasma', 'plasma'), ('Inferno', 'inferno'),
                   ('Magma', 'magma'), ('Cividis', 'cividis')],
    'Diverging & Additional': [('Red–Blue', 'RdBu_r'),
                              ('Brown–Green', 'BrBG'),
                              ('Seismic', 'seismic'),
                              ('Spectral', 'Spectral'),
                              ('Turbo', 'turbo')]
}
PALETTE_NAMES = frozenset(p for group in PALETTES.values() for _, p in group)
COMBINED_PALETTES = {
    # Physical meaning is unchanged: hue = frequency shift;
    # intensity/value = magnitude of tunneling current.
    'blue_red': ('Blue → Red', 2.0/3.0, 0.0),
    'purple_yellow': ('Purple → Yellow', 0.78, 1.0/6.0),
    'cyan_orange': ('Cyan → Orange', 0.50, 0.08),
    'green_magenta': ('Green → Magenta', 1.0/3.0, 5.0/6.0),
}
VIEWS = {
    'All 3': ('Current','FrequencyShift','Combined'),
    'Current + Frequency Shift': ('Current','FrequencyShift'),
    'Current + Combined': ('Current','Combined'),
    'Frequency Shift + Combined': ('FrequencyShift','Combined'),
    'Current': ('Current',),
    'Frequency Shift': ('FrequencyShift',),
    'Combined': ('Combined',),
}
DEFAULT_SEED = 2026
MAX_RELATIVE_Z_A = 1000.0  # Strict upper bound on an entered relative Z coordinate.
APP_NAME = 'TipVoxel'
APP_VERSION = '1.1'
APP_TITLE = f'{APP_NAME} {APP_VERSION}'
SOFTWARE_VERSION = APP_VERSION  # backwards compatible test/API alias
ICON_PNG = 'TipVoxel_1_1_256.png'  # single high-resolution GUI window icon
BRAND_HEADER_PNG = 'TipVoxel_1_1_brand_64.png'  # anti-aliased 64 px UI artwork
BRAND_ABOUT_PNG = 'TipVoxel_1_1_brand_96.png'  # anti-aliased 96 px About artwork

NOISE_KEY_RESOLUTION_A = 1e-6
_U64_MASK = (1 << 64) - 1
_NOISE_CHANNEL_SALTS = {
    'Current': 0xC04F5D4C4E0A7153,
    'FrequencyShift': 0xF3E45A1B9C65D207,
}


class DataToolError(Exception):
    """Expected invalid input/file condition; show a user-friendly error."""


def _decode_attr(value):
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='replace')
    if isinstance(value, np.ndarray):
        return np.array2string(value, separator=', ', precision=11)
    if isinstance(value, np.generic):
        return value.item()
    return value


def _range_float(val):
    if not np.isfinite(val):
        raise DataToolError('Coordinates must be finite real numbers.')
    return float(val)


def axis_bracket(axis: np.ndarray, coordinate: float) -> Tuple[int, int, float]:
    """Find physical-coordinate linear interpolation bracket, exact hits included.

    Tiny numeric tolerance is ONLY for IEEE representation of exact grid values;
    genuine intermediate coordinates are not snapped or rounded.
    """
    x = _range_float(coordinate)
    lo, hi = float(axis[0]), float(axis[-1])
    tolerance = 1e-11 * max(1.0, abs(lo), abs(hi))
    if x < lo - tolerance or x > hi + tolerance:
        raise DataToolError(f'Coordinate {x:.12g} Å outside [{lo:.12g}, {hi:.12g}] Å.')
    x = min(max(x, lo), hi)
    j = int(np.searchsorted(axis, x, side='left'))
    if j == len(axis):
        return len(axis) - 1, len(axis) - 1, 0.0
    if abs(x - float(axis[j])) <= tolerance:
        return j, j, 0.0
    if j == 0:
        return 0, 0, 0.0
    if abs(x - float(axis[j-1])) <= tolerance:
        return j-1, j-1, 0.0
    a, b = float(axis[j-1]), float(axis[j])
    return j-1, j, (x - a) / (b - a)


def weighted_pair(v0, v1, t: float):
    """Interpolation with a zero-weight neighbor completely excluded.

    Exact hits return original float32 object/array unchanged. Nonfinite active
    neighbors give NaN, rather than leaking infinity or filling missing data.
    """
    if t == 0.0:
        return v0
    if t == 1.0:
        return v1
    a, b = np.asarray(v0, dtype=np.float64), np.asarray(v1, dtype=np.float64)
    with np.errstate(invalid='ignore', over='ignore'):
        out = (1.0-t)*a + t*b
    out = np.where(np.isfinite(a) & np.isfinite(b), out, np.nan)
    return float(out) if out.ndim == 0 else out


def _open_validate(path: Path):
    """Fast structure checks; never read full 3-D data."""
    if not path.is_file():
        raise DataToolError(f'HDF5 file not found: {path}')
    try:
        h5 = h5py.File(path, 'r')
        for name in ('x','y','z','Current','FrequencyShift'):
            if name not in h5 or not isinstance(h5[name], h5py.Dataset):
                raise DataToolError(f'Missing required dataset: /{name}')
        axes = {name: np.asarray(h5[name][:], dtype=np.float64)
                for name in ('x','y','z')}
        for name, axis in axes.items():
            if (axis.ndim != 1 or len(axis) < 2 or
                    not np.all(np.isfinite(axis)) or
                    not np.all(np.diff(axis) > 0)):
                raise DataToolError(f'/{name} must be a finite, strictly increasing 1D axis.')
        shape = (len(axes['y']), len(axes['x']), len(axes['z']))
        for channel in CHANNELS:
            if h5[channel].shape != shape or h5[channel].dtype.kind != 'f':
                raise DataToolError(
                    f'/{channel} shape/type mismatch: {h5[channel].shape}; expected {shape}.')
        description = str(_decode_attr(h5.attrs.get('data_description',
                                     h5.attrs.get('description', ''))))
        if 'clean' not in description.lower():
            raise DataToolError('Expected a CLEAN continuous HDF5 (data_description). '
                                'Do not use the archived noisy combined HDF5.')
        order = _decode_attr(h5.attrs.get('axis_order', ''))
        if ''.join(str(order).lower().split()) != 'y,x,z':
            raise DataToolError(f'Unsupported axis_order={order!r}; expected y, x, z.')
        return h5, axes
    except Exception:
        # Close an open HDF5 even when structure validation fails.
        if 'h5' in locals():
            h5.close()
        raise


def validate_extended_z(value: float, measured_z: np.ndarray) -> float:
    """Accept measured Z and heights above it, but never invent lower-Z data.

    Synthetic upper-Z queries use the final CLEAN measured plane. This is a
    continuation of an explicitly processed boundary condition, NOT a claim
    that the experiment measured those heights.
    """
    z = _range_float(value)
    if z >= MAX_RELATIVE_Z_A:
        raise DataToolError(f'Relative Z must be less than {MAX_RELATIVE_Z_A:g} Å.')
    axis_bracket(measured_z, min(z, float(measured_z[-1])))
    return z


class CleanDataReader:
    """Context-managed HDF5 reader; read-only, small on-demand subsets."""
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self.h5 = None
        self.axes = None

    def __enter__(self):
        self.h5, self.axes = _open_validate(self.path)
        return self

    def __exit__(self, *_):
        if self.h5 is not None:
            self.h5.close()
        self.h5 = None

    def _plane_one(self, name: str, plane: str, coord: float):
        dset = self.h5[name]
        axisname = {'xy':'z', 'xz':'y', 'yz':'x'}[plane]
        if plane == 'xy':
            # Above acquisition range: reuse final clean XY plane, not its noise.
            coord = validate_extended_z(coord, self.axes['z'])
            i0, i1, w = axis_bracket(self.axes['z'], min(coord, float(self.axes['z'][-1])))
        else:
            i0, i1, w = axis_bracket(self.axes[axisname], coord)
        if plane == 'xy':
            a = dset[:, :, i0]
            if i0 == i1:
                return a
            return weighted_pair(a, dset[:, :, i1], w)
        if plane == 'xz':
            a = dset[i0, :, :].T  # (z,x) on plot, x horizontal
            if i0 == i1:
                return a
            return weighted_pair(a, dset[i1, :, :].T, w)
        a = dset[:, i0, :].T  # (z,y) on plot, y horizontal
        if i0 == i1:
            return a
        return weighted_pair(a, dset[:, i1, :].T, w)

    def plane(self, plane: str, coord: float):
        plane = plane.lower()
        if plane not in ('xy','xz','yz'):
            raise DataToolError(f'Unknown plane {plane!r}.')
        images = {c: self._plane_one(c, plane, coord) for c in CHANNELS}
        if plane == 'xy':
            horizontal, vertical = self.axes['x'], self.axes['y']
            xx, yy, zz = horizontal[None, :], vertical[:, None], float(coord)
        elif plane == 'xz':
            horizontal, vertical = self.axes['x'], self.axes['z']
            xx, yy, zz = horizontal[None, :], float(coord), vertical[:, None]
        else:
            horizontal, vertical = self.axes['y'], self.axes['z']
            xx, yy, zz = float(coord), horizontal[None, :], vertical[:, None]
        return PlaneData(plane, float(coord), horizontal.copy(), vertical.copy(),
                         images['Current'], images['FrequencyShift'], xx, yy, zz,
                         dataset_name=self.path.name,
                         system=str(_decode_attr(self.h5.attrs.get('system', ''))),
                         z_max=float(self.axes['z'][-1]))

    def _point_one(self, name: str, x: float, y: float, z: float):
        ix0, ix1, wx = axis_bracket(self.axes['x'], x)
        iy0, iy1, wy = axis_bracket(self.axes['y'], y)
        z = validate_extended_z(z, self.axes['z'])
        iz0, iz1, wz = axis_bracket(self.axes['z'], min(z, float(self.axes['z'][-1])))
        d = self.h5[name]
        # Exact grid queries must preserve the source float32 scalar unmodified.
        if ix0 == ix1 and iy0 == iy1 and iz0 == iz1:
            return d[iy0, ix0, iz0]
        # Compact rectangular hyperslab, at most 2x2x2 per channel.
        cube = d[iy0:iy1+1, ix0:ix1+1, iz0:iz1+1]
        ys = [(0, 1.0)] if iy0 == iy1 else [(0,1-wy),(1,wy)]
        xs = [(0, 1.0)] if ix0 == ix1 else [(0,1-wx),(1,wx)]
        zs = [(0, 1.0)] if iz0 == iz1 else [(0,1-wz),(1,wz)]
        result = 0.0
        for jj, yweight in ys:
            for ii, xweight in xs:
                for kk, zweight in zs:
                    weight = xweight*yweight*zweight
                    if weight <= 0.0:
                        continue
                    val = float(cube[jj,ii,kk])
                    if not np.isfinite(val):
                        return float('nan')
                    result += weight*val
        return result

    def point(self, x: float, y: float, z: float):
        # Validate all before reading any cube.
        for axis, val in (('x',x),('y',y)):
            axis_bracket(self.axes[axis], val)
        validate_extended_z(z, self.axes['z'])
        return {c: self._point_one(c,x,y,z) for c in CHANNELS}

    def noise_profiles(self):
        curves = {}
        for channel in CHANNELS:
            zp = f'Noise/{channel}/zMeasured'
            sp = f'Noise/{channel}/sigmaMeasured'
            if zp not in self.h5 or sp not in self.h5:
                raise DataToolError(f'Noise enabled but missing {zp} or {sp}.')
            z = np.asarray(self.h5[zp][:], dtype=np.float64).reshape(-1)
            sigma = np.asarray(self.h5[sp][:], dtype=np.float64).reshape(-1)
            if (len(z) < 2 or len(z) != len(sigma) or
                    not np.all(np.isfinite(z)) or not np.all(np.diff(z)>0) or
                    not np.all(np.isfinite(sigma)) or np.any(sigma<0)):
                raise DataToolError(f'Invalid measured empirical noise profile: {channel}.')
            curves[channel] = (z,sigma)
        return curves

    def data_info(self) -> str:
        a = self.h5.attrs
        def meta(k, default='not available'):
            return _decode_attr(a[k]) if k in a else default
        parts = [f'File: {self.path}', 'Coordinate datasets (pixel centers):']
        for name in ('x','y','z'):
            arr = self.axes[name]
            parts.append(f'  {name.upper()}: {arr[0]:.12g} to {arr[-1]:.12g} Å '
                         f'({len(arr)} points; mean step {np.mean(np.diff(arr)):.12g} Å)')
        parts.append('Cube datasets (NO full cube scan):')
        for name, keymin, keymax, unit in (
            ('Current','current_min','current_max','nA'),
            ('FrequencyShift','frequency_shift_min','frequency_shift_max','Hz')):
            d = self.h5[name]
            parts.append(f'  /{name}: shape={d.shape} [y,x,z], dtype={d.dtype}')
            parts.append(f'    Stored global min/max: {meta(keymin)} / {meta(keymax)} {unit}')
        for channel in CHANNELS:
            for suffix in ('zMeasured','sigmaMeasured'):
                name=f'Noise/{channel}/{suffix}'
                if name in self.h5 and isinstance(self.h5[name],h5py.Dataset):
                    parts.append(f'  /{name}: shape={self.h5[name].shape}, dtype={self.h5[name].dtype}')
        parts.extend((f'  System: {meta("system")}',
                      f'  Data: {meta("data_description")}',
                      '  Z is relative to the first measured plane, not an absolute tip–sample distance.'))
        return '\n'.join(parts)

    def metadata(self) -> str:
        parts = [f'File: {self.path}', 'Global HDF5 attributes:']
        for key,value in sorted(self.h5.attrs.items()):
            parts.append(f'  {key}: {_decode_attr(value)}')
        if not self.h5.attrs:
            parts.append('  (None found.)')
        return '\n'.join(parts)


@dataclass
class PlaneData:
    plane: str
    coordinate: float
    horizontal: np.ndarray
    vertical: np.ndarray
    current: np.ndarray
    df: np.ndarray
    xcoords: object  # broadcastable arrays or scalar
    ycoords: object
    zcoords: object
    dataset_name: Optional[str] = None
    system: Optional[str] = None
    z_max: Optional[float] = None


def pchip_sigma(z_requested, measured_z, measured_sigma):
    """PCHIP in measured interval, constant end values outside."""
    zz = np.asarray(z_requested, dtype=np.float64)
    zz = np.clip(zz, measured_z[0], measured_z[-1])
    interpolated = PchipInterpolator(measured_z, measured_sigma, extrapolate=False)(zz)
    # True endpoint hold: avoid last-bit PCHIP rounding at exact endpoints.
    return np.where(zz <= measured_z[0], measured_sigma[0],
                    np.where(zz >= measured_z[-1], measured_sigma[-1], interpolated))


def noise_profiles_at_z(noise_profiles, z_requested: float, data_z_max: float):
    """For a synthetic high-Z request, hold sigma at the LAST DATA Z plane.

    This wrapper leaves measured-range PCHIP and the original noise sampling
    algorithms untouched. It also works when a metadata noise profile happens
    to contain calibration Z coordinates beyond the 3D cube's final plane.
    Gaussian coordinate keys continue to use the requested (not clamped) Z.
    """
    if z_requested <= data_z_max:
        return noise_profiles
    held = {}
    for channel in CHANNELS:
        mz, sigma = noise_profiles[channel]
        end_sigma = float(pchip_sigma(data_z_max, mz, sigma))
        held[channel] = (np.asarray((data_z_max, data_z_max+1.),dtype=np.float64),
                         np.asarray((end_sigma, end_sigma),dtype=np.float64))
    return held


def _splitmix64(x):
    """Stable, vectorized 64-bit mixing; uint64 wrap is intentional."""
    with np.errstate(over='ignore'):
        x = np.asarray(x, dtype=np.uint64) + np.uint64(0x9e3779b97f4a7c15)
        x = (x ^ (x >> np.uint64(30))) * np.uint64(0xbf58476d1ce4e5b9)
        x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94d049bb133111eb)
        return x ^ (x >> np.uint64(31))


def gaussian_at_coordinates(x, y, z, channel: str, seed: int):
    """Stateless N(0,1) per (seed,channel,physical XYZ) via Box–Muller.

    Only noise *key* uses 1e-6 Å quantization; interpolation never does.
    This deliberately does not claim to reproduce spatially correlated noise.
    """
    if channel not in CHANNELS:
        raise DataToolError(f'Unknown noise channel {channel!r}.')
    if not isinstance(seed, (int, np.integer)) or not 0 <= seed <= _U64_MASK:
        raise DataToolError('Noise seed must be an integer from 0 to 2^64-1.')
    x, y, z = np.broadcast_arrays(np.asarray(x, dtype=np.float64),
                                   np.asarray(y, dtype=np.float64),
                                   np.asarray(z, dtype=np.float64))
    if not (np.all(np.isfinite(x)) and np.all(np.isfinite(y)) and np.all(np.isfinite(z))):
        raise DataToolError('Noise coordinate arrays must be finite.')
    def q(t):
        return np.rint(t / NOISE_KEY_RESOLUTION_A).astype(np.int64).view(np.uint64)
    h = _splitmix64(np.uint64(seed) ^ np.uint64(_NOISE_CHANNEL_SALTS[channel]))
    h = _splitmix64(h ^ _splitmix64(q(x) ^ np.uint64(0xA2C79BEA1F3468D5)))
    h = _splitmix64(h ^ _splitmix64(q(y) ^ np.uint64(0x1E2D3C4B5A697887)))
    h = _splitmix64(h ^ _splitmix64(q(z) ^ np.uint64(0xFEEDC0DEC0FFEE12)))
    h2 = _splitmix64(h ^ np.uint64(0xB16B00B5EEDBEEF3))
    # Half-count offset guarantees U strictly between 0 and 1 (no log(0)).
    u1 = (np.asarray(h >> np.uint64(11),dtype=np.float64) + 0.5) / (2.0**53)
    u2 = (np.asarray(h2 >> np.uint64(11),dtype=np.float64) + 0.5) / (2.0**53)
    u1 = np.clip(u1, np.nextafter(0.0,1.0), np.nextafter(1.0,0.0))
    return np.sqrt(-2.0*np.log(u1))*np.cos(2.0*np.pi*u2)


def add_noise_to_plane(clean: PlaneData, noise_profiles, seed: int):
    out = {}
    for name, values in (('Current',clean.current),('FrequencyShift',clean.df)):
        zmeas, sigma = noise_profiles[name]
        s = pchip_sigma(clean.zcoords,zmeas,sigma)
        g = gaussian_at_coordinates(clean.xcoords,clean.ycoords,clean.zcoords,name,seed)
        a = np.asarray(values, dtype=np.float64)
        out[name] = np.where(np.isfinite(a), a + np.broadcast_to(s,a.shape) *
                             np.broadcast_to(g,a.shape), np.nan)
    return out['Current'], out['FrequencyShift']


def add_noise_to_point(point_values, x,y,z, noise_profiles, seed):
    result = {}
    sigmas = {}
    for name in CHANNELS:
        zp, sp = noise_profiles[name]
        sigma = float(pchip_sigma(z,zp,sp))
        base = float(point_values[name])
        sigmas[name] = sigma
        result[name] = (base + sigma*float(gaussian_at_coordinates(x,y,z,name,seed))
                        if np.isfinite(base) else float('nan'))
    return result, sigmas


def _normalized_finite(a):
    a = np.asarray(a, dtype=np.float64)
    result = np.full(a.shape, np.nan)
    valid = np.isfinite(a)
    if not np.any(valid):
        return result
    lo, hi = a[valid].min(), a[valid].max()
    if lo == hi:
        result[valid] = 0.5
    else:
        result[valid] = (a[valid]-lo)/(hi-lo)
    return result


def combined_hsv(current, df, palette='blue_red', reverse=False):
    """Two-channel hue-brightness map; defaults retain verified prior HSV.

    Hue follows one of four explicit continuous (non-wrapping) paths. Value
    follows 0.2..1 from |Current|. Neither channel changes physically.
    """
    if palette not in COMBINED_PALETTES:
        raise DataToolError(f'Invalid Combined palette: {palette}.')
    ci, ff = np.asarray(current,dtype=np.float64), np.asarray(df,dtype=np.float64)
    if ci.shape != ff.shape:
        raise DataToolError('Current/Δf image shapes differ.')
    ok = np.isfinite(ci) & np.isfinite(ff)
    ni = _normalized_finite(np.where(ok,np.abs(ci),np.nan))
    nf = _normalized_finite(np.where(ok,ff,np.nan))
    t = np.nan_to_num(nf,nan=0.5)
    if reverse:
        t = 1.0-t
    h0,h1 = COMBINED_PALETTES[palette][1:]
    hue = h0 + (h1-h0)*t
    value = 0.2+0.8*np.nan_to_num(ni,nan=0.5)
    rgb = hsv_to_rgb(np.stack((hue, np.ones(ci.shape), value),axis=-1))
    rgb[~ok] = (0.5,0.5,0.5)
    return rgb


def combined_legend(palette='blue_red', reverse=False, nx=96, ny=40):
    """2-D physical color key: x is Δf rank, y is |I| rank."""
    df = np.broadcast_to(np.linspace(0,1,nx)[None,:],(ny,nx))
    current = np.broadcast_to(np.linspace(0,1,ny)[:,None],(ny,nx))
    return combined_hsv(current,df,palette,reverse)


def bilinear_plane_value(data, horizontal, vertical, x, y):
    """Interpolate a cached, clean 2-D plane at arbitrary physical coordinates.

    The user-facing hover uses this *before* generating noise at that very XYZ;
    never interpolate the already noisy pixels.
    """
    ix0,ix1,wx = axis_bracket(horizontal,x)
    iy0,iy1,wy = axis_bracket(vertical,y)
    v0 = weighted_pair(data[iy0,ix0],data[iy0,ix1],wx) if ix0!=ix1 else data[iy0,ix0]
    if iy0==iy1:
        return float(v0)
    v1 = weighted_pair(data[iy1,ix0],data[iy1,ix1],wx) if ix0!=ix1 else data[iy1,ix0]
    return float(weighted_pair(v0,v1,wy))


def finite_limits(arr, method: str, vmin=None, vmax=None):
    """Color scale ONLY; does not mutate/cap physical data."""
    if method == 'manual':
        if vmin is None or vmax is None or not np.isfinite(vmin) or not np.isfinite(vmax) or vmin >= vmax:
            raise DataToolError('Manual color range requires finite min < max.')
        return float(vmin), float(vmax)
    a = np.asarray(arr,dtype=np.float64)
    finite = a[np.isfinite(a)]
    if finite.size == 0:
        return 0.0, 1.0
    if method == 'auto':
        low, high = float(finite.min()), float(finite.max())
    elif method == 'percentile':
        low, high = (float(t) for t in np.percentile(finite,[1,99]))
    else:
        raise DataToolError(f'Unknown color-range mode {method!r}.')
    if low >= high:
        pad = max(abs(low)*0.01,1e-12)
        return low-pad, high+pad
    return low, high


@dataclass
class VisualSettings:
    current_cmap: str = 'magma'
    df_cmap: str = 'viridis'
    current_reverse: bool = False
    df_reverse: bool = False
    combined_palette: str = 'blue_red'
    combined_reverse: bool = False
    current_scale: str = 'linear'
    current_range: str = 'auto'
    df_range: str = 'auto'
    current_vmin: Optional[float] = None
    current_vmax: Optional[float] = None
    df_vmin: Optional[float] = None
    df_vmax: Optional[float] = None

    def validate(self):
        if self.combined_palette not in COMBINED_PALETTES:
            raise DataToolError('Invalid Combined palette.')
        if self.current_cmap not in PALETTE_NAMES or self.df_cmap not in PALETTE_NAMES:
            raise DataToolError('Invalid palette. Run -h to list available colormaps.')
        if self.current_scale not in ('linear','logabs'):
            raise DataToolError('Current scale must be linear or logabs.')
        if self.current_range not in ('auto','percentile','manual') or self.df_range not in ('auto','percentile','manual'):
            raise DataToolError('Color range must be auto, percentile, or manual.')
        if self.current_range == 'manual':
            finite_limits([], 'manual', self.current_vmin,self.current_vmax)
        if self.df_range == 'manual':
            finite_limits([], 'manual', self.df_vmin,self.df_vmax)


@dataclass(frozen=True)
class SurfaceConfig:
    """Camera and channel mapping for the new Combined 3D surface.

    The third axis is a signal (not physical topography). The other signal
    determines surface colors. Camera settings only change the presentation.
    """
    height_channel: str = 'Current'
    elevation: float = 35.0
    azimuth: float = -135.0
    max_samples: int = 100

    def validate(self):
        if self.height_channel not in CHANNELS:
            raise DataToolError('3D surface height must be Frequency Shift or Current.')
        if not (np.isfinite(self.elevation) and -90 <= self.elevation <= 90):
            raise DataToolError('3D elevation must be between -90 and 90 degrees.')
        if not (np.isfinite(self.azimuth) and -360 <= self.azimuth <= 360):
            raise DataToolError('3D azimuth must be between -360 and 360 degrees.')
        if not isinstance(self.max_samples,int) or not 2 <= self.max_samples <= 100:
            raise DataToolError('3D render resolution must be an integer from 2 to 100.')


def validate_noise_multiplier(value):
    """Only multiplies the empirical sigma; never changes the noise draw."""
    try:
        k=float(value)
    except (TypeError,ValueError) as exc:
        raise DataToolError('Noise multiplier must be from 0 to 3.') from exc
    if not np.isfinite(k) or not 0 <= k <= 3:
        raise DataToolError('Noise multiplier must be from 0 to 3.')
    return k


def scaled_noise_plane(clean: PlaneData, profiles, seed: int, multiplier=1.0):
    k=validate_noise_multiplier(multiplier)
    if k==0:
        return clean.current, clean.df
    current, df=add_noise_to_plane(clean,profiles,seed)
    if k==1:
        return current, df  # exactly identical to the original release
    return (np.asarray(clean.current,dtype=np.float64) +
            k*(current-np.asarray(clean.current,dtype=np.float64)),
            np.asarray(clean.df,dtype=np.float64) +
            k*(df-np.asarray(clean.df,dtype=np.float64)))


def scaled_noise_point(point_values,x,y,z,profiles,seed,multiplier=1.0):
    k=validate_noise_multiplier(multiplier)
    noisy, sigma=add_noise_to_point(point_values,x,y,z,profiles,seed)
    if k==1:
        return noisy,sigma
    result={name:float(point_values[name])+k*(noisy[name]-float(point_values[name]))
            for name in CHANNELS}
    return result,{name:k*sig for name,sig in sigma.items()}


def transform_current(values, scale):
    a = np.asarray(values, dtype=np.float64)
    if scale == 'linear':
        return np.where(np.isfinite(a), a, np.nan), np.zeros(a.shape,dtype=bool)
    if scale != 'logabs':
        raise DataToolError('Unknown Current display scale.')
    zero = np.isfinite(a) & (a == 0)
    with np.errstate(divide='ignore',invalid='ignore'):
        out = np.log10(np.abs(a))  # numeric I is in nA; ref = 1 nA
    out[~np.isfinite(out)] = np.nan
    return out, zero


def effective_palette_name(name, reverse=False):
    return ((name[:-2] if name.endswith('_r') else name+'_r') if reverse
            else name)


def _palette(name, reverse=False):
    actual = effective_palette_name(name, reverse)
    cmap = colormaps[actual].copy()
    cmap.set_bad('#808080')
    cmap.set_under('#000000')
    return cmap


def panel_color_data(data, channel, settings):
    settings.validate()
    if channel == 'Current':
        shown, zero = transform_current(data, settings.current_scale)
        low, high = finite_limits(shown, settings.current_range,
                                  settings.current_vmin,settings.current_vmax)
        # All finite outliers saturate at the chosen contrast limits,
        # WITHOUT modifying the original physical signal. The ONLY under-range
        # values are log10(0), which get the explicitly requested black color.
        # This distinction matters for Manual/Percentile color ranges.
        plotted = np.clip(shown, low, high)
        if settings.current_scale == 'logabs':
            plotted[zero] = np.nextafter(low,-np.inf)
        cmap = _palette(settings.current_cmap,settings.current_reverse)
        label = 'Current (nA)' if settings.current_scale=='linear' else 'log10(|I| / 1 nA)'
    elif channel == 'FrequencyShift':
        unscaled = np.asarray(data,dtype=np.float64)
        unscaled = np.where(np.isfinite(unscaled),unscaled,np.nan)
        low, high = finite_limits(unscaled,settings.df_range,
                                  settings.df_vmin,settings.df_vmax)
        # Saturation applies to the displayed color only, not the data.
        plotted = np.clip(unscaled,low,high)
        cmap = _palette(settings.df_cmap,settings.df_reverse)
        label = 'Δf (Hz)'
    else:
        raise DataToolError(f'Unknown channel {channel!r}.')
    return np.ma.masked_invalid(plotted), cmap, Normalize(vmin=low,vmax=high,clip=False), label


def format_display_number(value):
    """Seven significant digits for human-readable physical values only."""
    return f'{float(value):.7g}'


def constant_finite_value(values):
    """Return the common finite value, or None. Never use a tolerance."""
    a = np.asarray(values, dtype=np.float64)
    finite = a[np.isfinite(a)]
    if finite.size and finite.min() == finite.max():
        return float(finite[0])
    return None


def constant_color_value(data, channel, settings):
    """Classify the actual display-scale data BEFORE contrast clipping."""
    mode = settings.current_range if channel == 'Current' else settings.df_range
    if mode == 'manual':
        return None
    values = (transform_current(data, settings.current_scale)[0]
              if channel == 'Current' else data)
    return constant_finite_value(values)


def make_signal_colorbar(fig, mappable, constant_value=None, **kwargs):
    """For constant data, show a one-color legend with one truthful tick.

    Retain the nonsingular normalization for drawing the image/surface, but
    do not present its artificial padding as a physical signal range.
    Nonconstant data and manual ranges use the ordinary Matplotlib colorbar.
    """
    if constant_value is None:
        return fig.colorbar(mappable, **kwargs)
    from matplotlib.cm import ScalarMappable
    rgba = mappable.cmap(mappable.norm(constant_value))
    legend = ScalarMappable(
        norm=Normalize(vmin=mappable.norm.vmin, vmax=mappable.norm.vmax),
        cmap=ListedColormap([rgba], name='constant_signal'))
    return fig.colorbar(legend, ticks=FixedLocator([constant_value]),
                        format=FuncFormatter(lambda value, _: format_display_number(value)),
                        **kwargs)


def _pixel_extent(axis: np.ndarray):
    # HDF5 coordinate arrays are pixel centers, not pixel boundaries.
    return (float(axis[0] - (axis[1]-axis[0])/2),
            float(axis[-1] + (axis[-1]-axis[-2])/2))


def apply_coordinate_ticks(ax):
    """Readable, data-portable coordinate ticks for all 2D/3D orientations.

    MaxNLocator selects a *nice* approximate five-interval spacing using the
    visible axes limits.  Unlike a fixed 5 Å MultipleLocator it follows
    rectangle/manual zoom and pan without changing any scientific coordinates.
    Apply only to the physical in-plane axes, not the 3D signal-height axis.
    """
    for axis in (ax.xaxis, ax.yaxis):
        axis.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 2.5, 5, 10]))
        axis.set_major_formatter(FuncFormatter(
            lambda value, _: f'{0.0 if abs(value) < 1e-11 else value:.9g}'))


def apply_xy_ticks(ax, clean: PlaneData):
    """Compatibility wrapper: coordinate ticks now work for XY, XZ and YZ."""
    apply_coordinate_ticks(ax)


def clamp_view_interval(lo, hi, data_min, data_max):
    """Shift a requested view into data bounds without changing its zoom width.

    Zoomed-out regions wider than the measured domain become the full domain.
    Returned values are always increasing and finite. This applies to pan,
    rectangle zoom and manual limits; it never changes signal values.
    """
    lo,hi,data_min,data_max=map(float,(lo,hi,data_min,data_max))
    if not np.isfinite([lo,hi,data_min,data_max]).all() or not (lo<hi and data_min<data_max):
        raise DataToolError('View bounds must be finite, ordered intervals.')
    width=hi-lo
    span=data_max-data_min
    if width>=span:
        return data_min,data_max
    lo=max(data_min,min(lo,data_max-width))
    return lo,lo+width


def plane_data_limits(clean: PlaneData):
    """Plot coordinate bounds for the active plane (not extended point-query Z)."""
    h=np.asarray(clean.horizontal,dtype=float)
    v=np.asarray(clean.vertical,dtype=float)
    return float(h[0]),float(h[-1]),float(v[0]),float(v[-1])


def clamp_view_box(bounds, clean: PlaneData):
    xmin,xmax,ymin,ymax=plane_data_limits(clean)
    left,right=clamp_view_interval(bounds[0],bounds[1],xmin,xmax)
    bottom,top=clamp_view_interval(bounds[2],bounds[3],ymin,ymax)
    return left,right,bottom,top


def render_surface_panel(fig, current, df, clean: PlaneData,
                         settings: VisualSettings, config=None, axes=None,
                         colorbar_axis=None, compact_colorbar=False,
                         zoom_bounds=None, noisy=False, seed=DEFAULT_SEED,
                         noise_multiplier=1.0):
    """Render Combined as a true signal-height + other-signal-color 3D surface.

    Downsampling is DISPLAY ONLY. Scientific arrays, XYZ interpolation and
    measured noise remain unchanged, and all axes retain their physical units.
    """
    from matplotlib.cm import ScalarMappable
    config=config or SurfaceConfig()
    config.validate()
    settings.validate()
    ax=axes if axes is not None else fig.add_subplot(111,projection='3d')
    ax.set_proj_type('ortho')
    # No continuous mouse-driven rotation: stable static view / explicit Render.
    if hasattr(ax,'disable_mouse_rotation'):
        ax.disable_mouse_rotation()
    horizontal=np.asarray(clean.horizontal,dtype=np.float64)
    vertical=np.asarray(clean.vertical,dtype=np.float64)
    raw_height=np.asarray(df if config.height_channel=='FrequencyShift' else current,
                          dtype=np.float64)
    color_channel='Current' if config.height_channel=='FrequencyShift' else 'FrequencyShift'
    raw_color=np.asarray(current if color_channel=='Current' else df,dtype=np.float64)
    if zoom_bounds is not None:
        left,right,bottom,top=map(float,zoom_bounds)
        if not np.isfinite([left,right,bottom,top]).all() or not (left<right and bottom<top):
            raise DataToolError('Invalid zoom coordinates for 3D export.')
        cols=np.where((horizontal>=left)&(horizontal<=right))[0]
        rows=np.where((vertical>=bottom)&(vertical<=top))[0]
        if len(cols)<2 or len(rows)<2:
            raise DataToolError('3D zoom selection must include at least two samples on each axis.')
    else:
        cols=np.arange(len(horizontal));rows=np.arange(len(vertical))
    cols=cols[np.unique(np.rint(np.linspace(0,len(cols)-1,min(len(cols),config.max_samples))).astype(int))]
    rows=rows[np.unique(np.rint(np.linspace(0,len(rows)-1,min(len(rows),config.max_samples))).astype(int))]
    X,Y=np.meshgrid(horizontal[cols],vertical[rows])
    height=raw_height[np.ix_(rows,cols)]
    if config.height_channel=='Current' and settings.current_scale=='logabs':
        height,_=transform_current(height,'logabs')
    height=np.where(np.isfinite(height),height,np.nan)
    sampled_color=raw_color[np.ix_(rows,cols)]
    colored, cmap, norm, label=panel_color_data(sampled_color,color_channel,settings)
    constant_color=constant_color_value(sampled_color,color_channel,settings)
    constant_height=constant_finite_value(height)
    colors=cmap(norm(np.asarray(colored.filled(np.nan),dtype=np.float64)))
    if np.isfinite(height).any():
        ax.plot_surface(X,Y,height,facecolors=colors,rstride=1,cstride=1,
                        linewidth=0,antialiased=False,shade=False)
        zlo,zhi=finite_limits(height,'auto')
        ax.set_zlim(zlo,zhi)
    else:
        ax.set_zlim(0,1)
        ax.text2D(.5,.5,'No finite values for surface height',
                  transform=ax.transAxes,ha='center',fontsize=8)
    if clean.plane=='xy':
        xlabel,ylabel='X (Å)','Y (Å)'
    elif clean.plane=='xz':
        xlabel,ylabel='X (Å)','Relative Z (Å)'
    else:
        xlabel,ylabel='Y (Å)','Relative Z (Å)'
    ax.set_xlabel(xlabel,fontsize=7,labelpad=1)
    ax.set_ylabel(ylabel,fontsize=7,labelpad=1)
    zlabel=('Δf (Hz)' if config.height_channel=='FrequencyShift' else
            'Current (nA)' if settings.current_scale=='linear' else
            'log10(|I| / 1 nA)')
    ax.set_zlabel('')  # The signal units live in the stable title, not beside the colorbar.
    ax.tick_params(labelsize=6,pad=0)
    ax.set_xlim(float(X.min()),float(X.max()))
    ax.set_ylim(float(Y.min()),float(Y.max()))
    apply_coordinate_ticks(ax)
    if constant_height is not None:
        ax.zaxis.set_major_locator(FixedLocator([constant_height]))
        ax.zaxis.set_major_formatter(FuncFormatter(
            lambda value, _: format_display_number(value)))
    else:
        ax.zaxis.set_major_locator(MaxNLocator(nbins=5))
    # Horizontal physical aspect stays proportional. The height axis uses its
    # actual signal values with a readable normalized display box (different units).
    width=max(float(np.ptp(X)),1e-12)
    depth=max(float(np.ptp(Y)),1e-12)
    xy=max(width,depth)
    ax.set_box_aspect((width/xy,depth/xy,.72),zoom=.86)
    ax.view_init(elev=float(config.elevation),azim=float(config.azimuth))
    which={'xy':'Z','xz':'Y','yz':'X'}[clean.plane]
    ax.set_title(f'Combined 3D Surface · {clean.plane.upper()} {which}={clean.coordinate:.7g} Å\n'
                 f'Height: {zlabel}  |  Color: {label}\n'
                 + format_noise_label(noisy,seed,noise_multiplier)
                 + extension_title(clean), fontsize=7,pad=1)
    ax._tipvoxel_color = color_metadata(color_channel,settings,cmap,norm,constant_color)
    ax._tipvoxel_surface = {'height_channel':config.height_channel,
                            'color_channel':color_channel,
                            'elevation':float(ax.elev),'azimuth':float(ax.azim),
                            'height_limits':list(map(float,ax.get_zlim())),
                            'constant_height':constant_height,
                            'render_samples':[int(len(rows)),int(len(cols))],
                            'max_samples':config.max_samples}
    sm=ScalarMappable(norm=norm,cmap=cmap)
    sm.set_array(np.asarray(colored,dtype=np.float64))
    if colorbar_axis is not None:
        cb=make_signal_colorbar(fig,sm,constant_color,cax=colorbar_axis)
        cb.ax.tick_params(labelsize=7)
        # Heading starts at the left of the bar, matching compact 2D colorbars.
        heading=('nA' if settings.current_scale=='linear' else 'log₁₀\n(|I|/1 nA)') \
                 if color_channel=='Current' else 'Hz'
        cb.ax.set_title(heading,fontsize=7,pad=4,loc='left')
    else:
        cb=make_signal_colorbar(fig,sm,constant_color,ax=ax,shrink=.58,pad=.06,fraction=.045)
        cb.set_label(label,fontsize=8)
    return ax


def render_panel(fig, channel, data, clean: PlaneData, settings: VisualSettings,
                 noisy: bool, seed: int, subplot_spec=None, axes=None,
                 colorbar_axis=None, combined_caption=True, compact_colorbar=False,
                 surface_config=None, zoom_bounds=None, noise_multiplier=1.0):
    """Same figure renderer used by GUI and CLI PNG exporter."""
    ax = (axes if axes is not None else
          fig.add_subplot(subplot_spec) if subplot_spec is not None else fig.add_subplot(111))
    extent = (*_pixel_extent(clean.horizontal), *_pixel_extent(clean.vertical))
    labels = {'xy':('Å',''),
              'xz':('X (Å)','Relative Z (Å)'),
              'yz':('Y (Å)','Relative Z (Å)')}
    if channel == 'Combined':
        ci, ff = data
        # A 3D Axes must be supplied by callers (not a 2D imshow axes).
        if not hasattr(ax,'plot_surface'):
            # Remove the just-created 2D axes to replace with a 3D one.
            position=ax.get_position().bounds
            fig.delaxes(ax)
            ax=fig.add_axes(position,projection='3d')
        return render_surface_panel(fig,ci,ff,clean,settings,surface_config,
                                    axes=ax,colorbar_axis=colorbar_axis,
                                    compact_colorbar=compact_colorbar,
                                    zoom_bounds=zoom_bounds,noisy=noisy,seed=seed,
                                    noise_multiplier=noise_multiplier)
    else:
        img,cmap,norm,label = panel_color_data(data,channel,settings)
        constant_color=constant_color_value(data,channel,settings)
        ax._tipvoxel_color = color_metadata(channel,settings,cmap,norm,constant_color)
        im = ax.imshow(img,cmap=cmap,norm=norm,origin='lower',interpolation='nearest',
                       extent=extent,aspect='equal' if clean.plane=='xy' else 'auto')
        if colorbar_axis is not None:
            cb=make_signal_colorbar(fig,im,constant_color,cax=colorbar_axis,
                                    label='' if compact_colorbar else label)
            if compact_colorbar:
                # Small GUI 3-panel views: avoid vertical label text colliding
                # with the next panel's physical Y-axis, but keep the units.
                title = ('nA' if settings.current_scale == 'linear' else
                         'log₁₀\n(|I|/1 nA)') if channel == 'Current' else 'Hz'
                # Align the compact three-panel colorbar heading to the
                # LEFT edge of the color strip. Matplotlib's numerical offset
                # (e.g. 1e−9 − 1e−2) is a separate text artist and stays in its
                # default position; neither ticks nor color scaling change.
                cb.ax.set_title(title,fontsize=7 if channel=='Current' and
                                settings.current_scale=='logabs' else 8,
                                pad=4,loc='left')
                cb.ax.tick_params(labelsize=7)
        else:
            make_signal_colorbar(fig,im,constant_color,ax=ax,label=label,
                                 fraction=0.048,pad=0.025,shrink=.80)
        ax.set_title('Current' if channel=='Current' else 'Frequency Shift (Δf)',fontsize=10)
        if not np.isfinite(np.asarray(data)).any():
            ax.text(0.5,0.5,'No finite data',transform=ax.transAxes,
                    va='center',ha='center',fontsize=9,bbox={'facecolor':'white','alpha':0.8})
    ax.set_xlabel(labels[clean.plane][0],fontsize=9)
    ax.set_ylabel('' if clean.plane in ('xz','yz') else labels[clean.plane][1],fontsize=9)
    ax.tick_params(labelsize=8)
    apply_xy_ticks(ax,clean)
    position_text=(f"{clean.plane.upper()} "
                   f"{dict(xy='Z',xz='Y',yz='X')[clean.plane]}={clean.coordinate:.9g} Å")
    title=f"{ax.get_title()} | {position_text}\n{format_noise_label(noisy,seed,noise_multiplier)}"
    if clean.plane in ('xz','yz'):
        title+='\nVertical: Relative Z (Å) · Axes not equally scaled'
    ax.set_title(title+extension_title(clean),fontsize=8 if clean.plane!='xy' else 9)
    return ax


def _safe_coord_filename(value: float):
    """Shortest round-tripping float representation, without redundant .0."""
    value=float(value)
    if not math.isfinite(value):
        raise DataToolError('Filename coordinates must be finite.')
    if value==0:
        return '0'
    # Keep valid tiny/large CLI values within ordinary filename lengths.
    if abs(value)<1e-6 or abs(value)>=1e12:
        return repr(value)
    return np.format_float_positional(value,unique=True,trim='-')


def _multiplier_text(value):
    text=_safe_coord_filename(validate_noise_multiplier(value))
    if 'e' in text.lower():
        return text
    if '.' not in text:
        return text+'.00'
    return text+'0'*max(0,2-len(text.split('.')[1]))


def format_noise_label(noise, seed, multiplier=1.0):
    return f'Noise: {_multiplier_text(multiplier)}× | Seed: {seed}' if noise else 'No noise'


def extension_title(clean):
    return ('\nSynthetic Z extension' if is_synthetic_extension(clean) else '')


def is_synthetic_extension(clean):
    return bool(clean.plane=='xy' and clean.z_max is not None and clean.coordinate>clean.z_max)


def build_export_filename(clean, channels, noise, seed, noise_multiplier=1.0,
                          surface_config=None):
    channels=tuple(channels)
    ordered=tuple(ch for ch in (*CHANNELS,'Combined') if ch in channels)
    if not ordered or len(ordered)!=len(channels):
        raise DataToolError('Invalid PNG channel selection.')
    content='_'.join('3D' if ch=='Combined' else ch for ch in ordered)
    axis={'xy':'Z','xz':'Y','yz':'X'}[clean.plane]
    mode=f'N{_multiplier_text(noise_multiplier)}_S{seed}' if noise else 'NoNoise'
    name=f'{content}_{clean.plane.upper()}_{axis}{_safe_coord_filename(clean.coordinate)}_{mode}'
    if 'Combined' in ordered:
        cfg=surface_config or SurfaceConfig()
        cfg.validate()
        name+=f'_H{cfg.height_channel}_El{_safe_coord_filename(cfg.elevation)}_Az{_safe_coord_filename(cfg.azimuth)}'
    return name+'.png'


def color_metadata(channel,settings,cmap,norm,constant_value=None):
    limits=[float(norm.vmin),float(norm.vmax)]
    return {'channel':channel,'colormap':cmap.name,
            'scale':settings.current_scale if channel=='Current' else 'linear',
            'range_mode':settings.current_range if channel=='Current' else settings.df_range,
            'color_limits':limits if constant_value is None else [constant_value,constant_value],
            'constant_value':constant_value,
            'render_normalization_limits':limits}


def png_metadata(clean, panels, noise, seed, multiplier, settings, export_scope):
    """Record the actual rendered axes/norms, not draft controls or guessed limits."""
    entries={}
    for channel,ax in panels:
        item={'x_limits':list(map(float,ax.get_xlim())),
              'y_limits':list(map(float,ax.get_ylim())),
              'color':ax._tipvoxel_color}
        if channel=='Combined':
            item['surface']=dict(ax._tipvoxel_surface)
            item['surface']['height_scale']=(settings.current_scale if
                item['surface']['height_channel']=='Current' else 'linear')
        entries['3D' if channel=='Combined' else channel]=item
    timestamp=datetime.now(timezone.utc).isoformat()
    info={'software':APP_TITLE,'creation_time_utc':timestamp,
          'dataset':clean.dataset_name,'system':clean.system,
          'plane':clean.plane.upper(),'coordinate_axis':{'xy':'Z','xz':'Y','yz':'X'}[clean.plane],
          'coordinate_A':float(clean.coordinate),'coordinate_unit':'Å',
          'noise_enabled':bool(noise),'noise_multiplier':float(multiplier) if noise else 0.0,
          'random_seed':int(seed) if noise else None,
          'synthetic_z_extension':is_synthetic_extension(clean),
          'data_z_max_A':clean.z_max,'export_scope':export_scope,'dpi':300,
          'panel_order':list(entries),'panels':entries}
    return {'Software':APP_TITLE,'Creation Time':timestamp,
            'Description':json.dumps(info,ensure_ascii=True,allow_nan=False)}


def _unique_output_paths(directory: Path, names):
    """Reserve a consistently numbered triple of paths, never overwrite."""
    directory.mkdir(parents=True,exist_ok=True)
    n = 1
    while True:
        suffix = '' if n==1 else f'_{n:02d}'
        paths = [directory / (s + suffix + '.png') for s in names]
        if not any(p.exists() for p in paths):
            return paths
        n += 1


def export_figure_layout(clean: PlaneData):
    """Identical image and right-legend geometry for all exported channels.

    The image axes are identical for Current, Frequency Shift and Combined;
    the 3D Combined colorbar occupies the same reserved right-hand rail.
    XZ/YZ 2D cuts use auto aspect while XY uses equal physical aspect.
    """
    if clean.plane == 'xy':
        figsize=(7.2,6.4)
        image_axes=(.115,.145,.66,.74)
    else:
        figsize=(7.2,8.6)
        image_axes=(.130,.110,.59,.745)
    # Fixed normalized positioning makes 2D and 3D panel geometry consistent.
    color_rail=(.820,.285,.032,.445)
    combined_rail=(.820,.285,.032,.445)
    return figsize,image_axes,color_rail,combined_rail


def draw_combined_key(fig, rect, palette, reverse):
    """Readable 2-D hue/brightness legend occupying the export color rail.

    Low/high describe normalized color encoding; the key is qualitative, not
    a quantitative Hz/nA scale.  Put labels to the RIGHT so they do not
    collide with the data image's physical Y-axis labels.
    """
    ax=fig.add_axes(rect)
    ax.imshow(combined_legend(palette,reverse),origin='lower',aspect='auto',
              interpolation='nearest',extent=(0,1,0,1))
    ax.set_xticks((0,1),('Low','High'),fontsize=7)
    ax.set_yticks((0,1),('Low','High'),fontsize=7)
    ax.yaxis.tick_right()
    ax.yaxis.set_label_position('right')
    ax.set_xlabel('Δf (hue)',fontsize=8,labelpad=3)
    ax.set_ylabel('|I| (brightness)',fontsize=8,labelpad=3)
    ax.tick_params(axis='both',length=3,pad=3)
    return ax


def export_pngs(clean: PlaneData, current, df, settings: VisualSettings,
                noise: bool, seed: int, output_dir: Path, channels=None,
                zoom_bounds=None, surface_config=None, noise_multiplier=1.0):
    """Export selected, independent, balanced 300 DPI PNGs without overwrite.

    zoom_bounds = (x_min,x_max,y_min,y_max) in physical plot axes. This is
    visual cropping, NOT a new model, resampling, or changed physical data.
    """
    settings.validate()
    channels = tuple(channels or CHANNELS+('Combined',))
    if not channels or any(ch not in (*CHANNELS,'Combined') for ch in channels):
        raise DataToolError('Invalid PNG channel selection.')
    noise_multiplier=validate_noise_multiplier(noise_multiplier)
    surface_config=surface_config or SurfaceConfig()
    surface_config.validate()
    names=[Path(build_export_filename(clean,(ch,),noise,seed,noise_multiplier,
                                     surface_config)).stem for ch in channels]
    paths = _unique_output_paths(Path(output_dir),names)
    created = []
    try:
        for channel,path in zip(channels,paths):
            # The SAME physical image axes and the SAME reserved legend rail
            # are used for Current, Frequency Shift and Combined (per plane).
            figsize, plotrect, colorrect, legendrect=export_figure_layout(clean)
            fig=Figure(figsize=figsize,dpi=100,facecolor='white')
            FigureCanvasAgg(fig)
            ax=fig.add_axes(plotrect)
            cbax=fig.add_axes(colorrect)
            content=(current if channel=='Current' else df if channel=='FrequencyShift'
                     else (current,df))
            if channel=='Combined':
                fig.delaxes(ax)
                ax=fig.add_axes(plotrect,projection='3d')
            render_panel(fig,channel,content,clean,settings,noise,seed,
                         axes=ax,colorbar_axis=cbax,combined_caption=False,
                         surface_config=surface_config,
                         zoom_bounds=zoom_bounds if channel=='Combined' else None,
                         noise_multiplier=noise_multiplier)
            if zoom_bounds is not None and channel!='Combined':
                xmin,xmax,ymin,ymax = map(float,zoom_bounds)
                if not (np.isfinite([xmin,xmax,ymin,ymax]).all() and xmin<xmax and ymin<ymax):
                    raise DataToolError('Invalid zoom coordinates for export.')
                xlo,xhi=_pixel_extent(clean.horizontal)
                ylo,yhi=_pixel_extent(clean.vertical)
                ax.set_xlim(max(xlo,xmin),min(xhi,xmax))
                ax.set_ylim(max(ylo,ymin),min(yhi,ymax))
            # Use exclusive file creation so existing exports are never lost.
            try:
                with open(path,'xb') as f:
                    created.append(path)
                    fig.savefig(f,format='png',dpi=300,metadata=png_metadata(
                        clean,[(channel,ax)],noise,seed,noise_multiplier,settings,
                        'Current Zoom' if zoom_bounds is not None else 'Full Image'))
            finally:
                fig.clear()
    except Exception:
        for path in created:
            try:path.unlink()
            except OSError:pass
        raise
    return paths


def visible_panel_layout(channels):
    """Channel-specific figure areas, never place axes behind colorbars.

    XY retains equal aspect; XZ/YZ use auto aspect to fill the axes.
    These rectangles reserve space for axes and colorbars only.
    """
    channels=tuple(channels)
    if len(channels)==1:
        ch=channels[0]
        return ({ch:{'ax':(.17,.13,.66,.73),'cb':(.865,.245,.023,.50)}} if ch=='Combined'
                else {ch:{'ax':(.27,.13,.48,.73),
                          'cb':(.790,.245,.023,.50)}})
    if len(channels)==2:
        positions={
            channels[0]:{'ax':(.07,.17,.335,.68)},
            channels[1]:{'ax':(.56,.17,.335,.68)},
        }
        for i,ch in enumerate(channels):
            positions[ch]['cb']=(.422 if i==0 else .905,.265,.018,.49)
        return positions
    if channels==('Current','FrequencyShift','Combined'):
        return {
            'Current':{'ax':(.028,.20,.245,.59),'cb':(.285,.28,.013,.42)},
            'FrequencyShift':{'ax':(.360,.20,.245,.59),'cb':(.615,.28,.013,.42)},
            'Combined':{'ax':(.690,.20,.245,.59),'cb':(.948,.28,.012,.42)},
        }
    raise DataToolError('Unsupported image layout selection.')



def export_visible_composite_png(clean: PlaneData, current, df,
                                 settings: VisualSettings, noise: bool,
                                 seed: int, output_file: Path, channels,
                                 surface_config=None, zoom_bounds=None,
                                 view_bounds_by_channel=None, noise_multiplier=1.0):
    """One publication-quality PNG of exactly the selected display panels.

    Render from the same underlying data/plot functions as the GUI: separate
    physical image axes, colorbars, and the selected 3D camera.  Composite 3D
    is kept in its current full-view form (2D zoom does not change the visible
    3D surface in the GUI).  Never overwrite an existing output.
    """
    settings.validate()
    channels=tuple(channels)
    if not channels or len(set(channels)) != len(channels) or any(
            ch not in ('Current','FrequencyShift','Combined') for ch in channels):
        raise DataToolError('Select at least one valid visible panel.')
    if channels != tuple(ch for ch in ('Current','FrequencyShift','Combined')
                         if ch in channels):
        raise DataToolError('Visible panels must be given in display order.')
    surface_config=surface_config or SurfaceConfig()
    surface_config.validate()
    if zoom_bounds is not None:
        zoom_bounds=clamp_view_box(zoom_bounds,clean)
    noise_multiplier=validate_noise_multiplier(noise_multiplier)
    layout=visible_panel_layout(channels)
    fig=Figure(figsize=(12,7),dpi=100,facecolor='white')
    FigureCanvasAgg(fig)
    rendered=[]
    try:
        for channel in channels:
            rect=layout[channel]
            cbax=fig.add_axes(rect['cb'])
            if channel=='Combined':
                ax=fig.add_axes(rect['ax'],projection='3d')
                render_surface_panel(fig,current,df,clean,settings,surface_config,
                                     axes=ax,colorbar_axis=cbax,
                                     compact_colorbar=len(channels)==3,noisy=noise,seed=seed,
                                     noise_multiplier=noise_multiplier)
            else:
                ax=fig.add_axes(rect['ax'])
                render_panel(fig,channel,current if channel=='Current' else df,
                             clean,settings,noise,seed,axes=ax,colorbar_axis=cbax,
                             compact_colorbar=len(channels)==3,noise_multiplier=noise_multiplier)
                visible_bounds=(view_bounds_by_channel or {}).get(channel,zoom_bounds)
                if visible_bounds is not None:
                    visible_bounds=clamp_view_box(visible_bounds,clean)
                    ax.set_xlim(*visible_bounds[:2]);ax.set_ylim(*visible_bounds[2:])
            rendered.append((channel,ax))
        output_file=Path(output_file)
        output_file.parent.mkdir(parents=True,exist_ok=True)
        try:
            with open(output_file,'xb') as stream:
                try:
                    fig.savefig(stream,format='png',dpi=300,facecolor='white',
                                metadata=png_metadata(clean,rendered,noise,seed,noise_multiplier,
                                    settings,'Current Zoom' if zoom_bounds is not None or view_bounds_by_channel else 'Full Image'))
                except Exception:
                    stream.close()
                    output_file.unlink(missing_ok=True)
                    raise
        except FileExistsError as exc:
            raise DataToolError(f'File already exists; choose another name: {output_file.name}') from exc
        return output_file
    finally:
        fig.clear()



def export_three_pngs(clean: PlaneData, current, df, settings: VisualSettings,
                      noise: bool, seed: int, output_dir: Path):
    """Backward-compatible 3-file CLI/API export."""
    return export_pngs(clean,current,df,settings,noise,seed,output_dir)


def resolve_file(userfile):
    if userfile:
        return Path(userfile).expanduser().resolve()
    # Prefer the script's own directory; not the process working directory.
    return Path(__file__).resolve().parent / DEFAULT_FILE


def create_parser():
    parser = argparse.ArgumentParser(
        description='Clean AFM–STM data reader. Coordinates in Å. '
                    'HDF5 axes are Current[y,x,z]. Z is relative.',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument('--version',action='version',version=APP_TITLE)
    parser.add_argument('-f','--file',help='Input HDF5 (defaults to file beside this script).')
    parser.add_argument('-i','--info',action='store_true',help='Fast data dimensions/ranges/min/max (attributes only).')
    parser.add_argument('-I','--metadata',action='store_true',help='Show complete recorded global HDF5 metadata.')
    parser.add_argument('-x',type=float,help='Fix X to get YZ, or part of XYZ point query.')
    parser.add_argument('-y',type=float,help='Fix Y to get XZ, or part of XYZ point query.')
    parser.add_argument('-z',type=float,help='Fix Z to get XY, or part of XYZ point query.')
    parser.add_argument('--gui',action='store_true',help='Launch graphical interface (default without other action).')
    parser.add_argument('--noise',action='store_true',help='Add empirical Gaussian noise AFTER clean interpolation.')
    parser.add_argument('--seed',type=int,default=DEFAULT_SEED,help='Seed determines the noise pattern; same seed and coordinates reproduce it, changing seed generates a new pattern.')
    parser.add_argument('--noise-multiplier',type=float,default=1.0,
                        help='Scale empirical Gaussian noise standard deviation from 0 to 3 (requires --noise).')
    parser.add_argument('--surface-height',choices=['FrequencyShift','Current'],default='Current')
    parser.add_argument('--surface-elevation',type=float,default=35.)
    parser.add_argument('--surface-azimuth',type=float,default=-135.)
    parser.add_argument('--current-cmap',choices=sorted(PALETTE_NAMES),default='magma')
    parser.add_argument('--df-cmap',choices=sorted(PALETTE_NAMES),default='viridis')
    parser.add_argument('--current-reverse',action='store_true')
    parser.add_argument('--df-reverse',action='store_true')
    parser.add_argument('--combined-palette',choices=list(COMBINED_PALETTES),default='blue_red',
                        help='Legacy 2D HSV option (ignored by the 3D Combined surface).')
    parser.add_argument('--combined-reverse',action='store_true',
                        help='Legacy HSV option (ignored by the 3D Combined surface).')
    parser.add_argument('--current-scale',choices=['linear','logabs'],default='linear')
    parser.add_argument('--current-range',choices=['auto','percentile','manual'],default='auto')
    parser.add_argument('--df-range',choices=['auto','percentile','manual'],default='auto')
    parser.add_argument('--current-vmin',type=float)
    parser.add_argument('--current-vmax',type=float)
    parser.add_argument('--df-vmin',type=float)
    parser.add_argument('--df-vmax',type=float)
    parser.add_argument('--output-dir',help='Output directory for CLI PNGs.')
    return parser


def _settings_from_args(args):
    settings = VisualSettings(
        current_cmap=args.current_cmap,df_cmap=args.df_cmap,
        current_reverse=args.current_reverse,df_reverse=args.df_reverse,
        combined_palette=args.combined_palette,combined_reverse=args.combined_reverse,
        current_scale=args.current_scale,current_range=args.current_range,
        df_range=args.df_range,current_vmin=args.current_vmin,
        current_vmax=args.current_vmax,df_vmin=args.df_vmin,df_vmax=args.df_vmax)
    settings.validate()
    return settings


def _validate_seed(seed):
    if not isinstance(seed,int) or not 0 <= seed <= _U64_MASK:
        raise DataToolError('Seed must be an integer between 0 and 18446744073709551615.')


def _console_print(*values, file=None):
    """Print Unicode safely on Windows consoles and redirected cp1252 streams.

    Preserve scientific symbols when the output encoding supports them.
    For a legacy code page, replace common symbols by readable ASCII labels;
    fall back to escaped Unicode only for other unrepresentable characters.
    This does not change GUI text, HDF5 data, calculations, or PNG labels.
    """
    stream = file if file is not None else sys.stdout
    message = ' '.join(str(value) for value in values)
    encoding = getattr(stream, 'encoding', None) or 'utf-8'
    try:
        message.encode(encoding, errors='strict')
    except UnicodeEncodeError:
        substitutions = {'σ': 'sigma', 'Δ': 'Delta', 'Å': 'Angstrom',
                         '→': '->', '–': '-', '−': '-', '…': '...'}
        for original, fallback in substitutions.items():
            message = message.replace(original, fallback)
        message = message.encode(encoding, errors='backslashreplace').decode(encoding)
    print(message, file=stream)


def _format_number(x):
    return f'{float(x):.12g}'


def _point_message(x,y,z,clean,with_noise=None,sigma=None,measured_z_max=None,display=False):
    format_value = format_display_number if display else _format_number
    lines = [f'Point X={x:.9g} Å, Y={y:.9g} Å, Relative Z={z:.9g} Å',
             f"  Clean Current:          {format_value(clean['Current'])} nA",
             f"  Clean Frequency Shift:  {format_value(clean['FrequencyShift'])} Hz"]
    if with_noise is not None:
        lines.extend((f"  σ_Current(Z):           {format_value(sigma['Current'])} nA",
                      f"  σ_FrequencyShift(Z):    {format_value(sigma['FrequencyShift'])} Hz",
                      f"  Noise-added Current:    {format_value(with_noise['Current'])} nA",
                      f"  Noise-added Δf:         {format_value(with_noise['FrequencyShift'])} Hz"))
    else:
        lines.append('  Noise: OFF')
    if measured_z_max is not None and z>measured_z_max:
        lines.append('  Above measured Z: final clean XY plane with synthetic noise, if enabled.')
    return '\n'.join(lines)


def cli_main(args):
    settings = _settings_from_args(args)
    _validate_seed(args.seed)
    k=validate_noise_multiplier(args.noise_multiplier)
    surface_config=SurfaceConfig(args.surface_height,args.surface_elevation,args.surface_azimuth)
    surface_config.validate()
    filename = resolve_file(args.file)
    ncoord = sum(v is not None for v in (args.x,args.y,args.z))
    if args.info and args.metadata:
        raise DataToolError('Choose either -i (Data Info) or -I (Metadata).')
    if (args.info or args.metadata) and ncoord:
        raise DataToolError('Do not combine -i/-I with coordinate queries.')
    if ncoord not in (0,1,3):
        raise DataToolError('Give one coordinate for a plane or all three for a point.')
    with CleanDataReader(filename) as r:
        if args.info:
            _console_print(r.data_info()); return
        if args.metadata:
            _console_print(r.metadata()); return
        if not ncoord:
            raise DataToolError('No query specified. Use -h, -i, -I, -x/-y/-z, or --gui.')
        noise_profiles = r.noise_profiles() if args.noise else None
        if ncoord == 3:
            x,y,z = args.x,args.y,args.z
            values = r.point(x,y,z)
            if args.noise:
                noise_profiles=noise_profiles_at_z(noise_profiles,z,float(r.axes['z'][-1]))
            noisy, sigma = (scaled_noise_point(values,x,y,z,noise_profiles,args.seed,k)
                            if args.noise else (None,None))
            _console_print(_point_message(x,y,z,values,noisy,sigma,float(r.axes['z'][-1])))
            return
        if args.z is not None:
            plane, val = 'xy',args.z
        elif args.y is not None:
            plane,val = 'xz',args.y
        else:
            plane,val = 'yz',args.x
        data = r.plane(plane,val)
        if args.noise and plane=='xy':
            noise_profiles=noise_profiles_at_z(noise_profiles,val,float(r.axes['z'][-1]))
    if args.noise:
        cur, df = scaled_noise_plane(data,noise_profiles,args.seed,k)
    else:
        cur, df = data.current, data.df
    destination = Path(args.output_dir).expanduser().resolve() if args.output_dir else filename.parent / 'TipVoxel_1_1_exports'
    paths = export_pngs(data,cur,df,settings,args.noise,args.seed,destination,
                       surface_config=surface_config,noise_multiplier=k)
    for path in paths:
        _console_print('Saved:',path)


# ============================================================
# GUI: imported and constructed ONLY for graphical invocation.
# ============================================================

def launch_gui(initial_file=None, startup_settings=None, startup_noise=True,
               startup_seed=DEFAULT_SEED, _test_hook=None, startup_noise_multiplier=1.0):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

    class CompactToolbar(NavigationToolbar2Tk):
        """Standard scientific actions, minus ineffectual Configure Subplots."""
        toolitems = tuple(t for t in NavigationToolbar2Tk.toolitems
                          if t[0] not in ('Subplots', 'Customize'))

    class ToolGUI:
        def __init__(self, root):
            self.root = root
            root.title(APP_TITLE)
            self._apply_window_icon(root)
            root.geometry('1440x850')
            root.minsize(1020,650)
            try:
                # On Windows this means maximized, NOT kiosk full-screen.
                if sys.platform == 'win32':
                    root.state('zoomed')
            except tk.TclError:
                pass
            style=ttk.Style(root)
            style.configure('ActiveMode.TButton',padding=(18,15),font=('TkDefaultFont',12,'bold'))
            style.configure('OtherMode.TButton',padding=(18,15),font=('TkDefaultFont',11))
            style.configure('Primary.TButton',padding=(12,9),font=('TkDefaultFont',10,'bold'))
            style.configure('BigValue.TLabel',font=('TkDefaultFont',21,'bold'))
            style.configure('PaneHeading.TLabel',font=('TkDefaultFont',12,'bold'))
            self.path=None
            self.axes=None
            self.noise_profiles=None
            self.clean_plane=None
            self.latest_request=0
            self._pending=None
            self._active_worker=False
            self._work_lock=threading.Lock()
            self._results=queue.Queue()
            self._closing=False
            self._suspend_render=False
            self._suppress_stale=False
            self._requested_display=None
            self._selected_axes=[]
            self._axes_channel={}
            self._crosshairs=[]
            self._marker_outlines=[]
            self._zoom_bounds=None
            self._syncing_limits=False
            self._dirty=False
            self._locked_limits={'Current':None,'FrequencyShift':None}
            self._hover_cache=None
            self._shown_current=None
            self._shown_df=None
            self._shown_noise=False
            self._shown_seed=DEFAULT_SEED
            self._shown_noise_multiplier=1.0
            self._shown_settings=None
            self._shown_surface_config=None
            self._surface_snapshot=None  # last auto-rendered 3D data/camera
            self._surface_pending=False
            self._last_selected_xyz=None
            self._last_query=None
            self._point_dirty=False
            self.last_point_result=''
            self._slider_pending=None
            self._xy_slider_upper=None  # unchanged when switching planes; reset per HDF5
            self._sections={}
            self.mode_var=tk.StringVar(value='Image Viewer')
            self.file_var=tk.StringVar(value='No file loaded')
            self.status_var=tk.StringVar(value='Open a clean HDF5 file.')
            self.display_var=tk.StringVar(value='No image loaded')
            self.hover_var=tk.StringVar(value='Mouse Position: move over an image to inspect values.')
            self.selected_coords_var=tk.StringVar(value='Selected Point: none — click an image')
            self.selected_values_var=tk.StringVar(value='')
            self.point_fresh_var=tk.StringVar(value='Enter XYZ coordinates and select Query Point.')
            self.plane_var=tk.StringVar(value='xy')
            self.coord_var=tk.StringVar(value='0')
            self.visible_channel_vars={channel:tk.BooleanVar(value=True)
                                       for channel in ('Current','FrequencyShift','Combined')}
            initial=startup_settings or VisualSettings()
            self.current_cmap_var=tk.StringVar(value=initial.current_cmap)
            self.df_cmap_var=tk.StringVar(value=initial.df_cmap)
            self.current_rev_var=tk.BooleanVar(value=initial.current_reverse)
            self.df_rev_var=tk.BooleanVar(value=initial.df_reverse)
            self.combined_palette_var=tk.StringVar(value=initial.combined_palette)
            self.combined_rev_var=tk.BooleanVar(value=initial.combined_reverse)
            self.current_scale_var=tk.StringVar(value=initial.current_scale)
            self.current_range_var=tk.StringVar(value=initial.current_range)
            self.df_range_var=tk.StringVar(value=initial.df_range)
            self.current_vmin_var=tk.StringVar(value='' if initial.current_vmin is None else str(initial.current_vmin))
            self.current_vmax_var=tk.StringVar(value='' if initial.current_vmax is None else str(initial.current_vmax))
            self.df_vmin_var=tk.StringVar(value='' if initial.df_vmin is None else str(initial.df_vmin))
            self.df_vmax_var=tk.StringVar(value='' if initial.df_vmax is None else str(initial.df_vmax))
            self.current_lock_var=tk.BooleanVar(value=False)
            self.df_lock_var=tk.BooleanVar(value=False)
            self.noise_var=tk.BooleanVar(value=startup_noise)
            self.noise_status=tk.StringVar(value='WITH NOISE' if startup_noise else 'WITHOUT NOISE')
            self.seed_var=tk.StringVar(value=str(startup_seed))
            self.noise_multiplier_var=tk.DoubleVar(value=validate_noise_multiplier(startup_noise_multiplier))
            self.noise_multiplier_label=tk.StringVar(value=f'{startup_noise_multiplier:.2f}×')
            self.surface_height_var=tk.StringVar(value='Current')
            self.surface_elev_var=tk.StringVar(value='35')
            self.surface_az_var=tk.StringVar(value='-135')
            self.surface_status_var=tk.StringVar(value='3D view updates automatically.')
            self.surface_advanced=tk.BooleanVar(value=False)
            self.surface_corner_label=tk.StringVar(value='Selected: Xmin, Ymin')
            self.link_var=tk.BooleanVar(value=True)
            self.export_scope_var=tk.StringVar(value='Full Image')
            self.point_x=tk.StringVar(value='4.350')
            self.point_y=tk.StringVar(value='7.250')
            self.point_z=tk.StringVar(value='1.013')
            self._construct()
            self._sync_noise_controls()
            self.coord_var.trace_add('write',lambda *_:self._mark_image_pending())
            for v in (self.point_x,self.point_y,self.point_z):
                v.trace_add('write',lambda *_:self._mark_query_pending())
            self.root.protocol('WM_DELETE_WINDOW',self.close)
            self.root.bind('<Control-o>',lambda e:self.open_dialog())
            self.root.bind('<Control-s>',lambda e:self._shortcut_export())
            self.root.bind('<Return>',self._enter)
            self.root.bind('<Escape>',self._escape)
            self.root.after(60,self._poll_worker)
            file_to_open=Path(initial_file) if initial_file else resolve_file(None)
            if file_to_open.is_file():
                self.load_file(file_to_open)
            else:
                self.root.after(100,self.open_dialog)

        def _apply_window_icon(self, window):
            """Use the tested 256px application icon; keep logos independent.

            No platform-specific .ico override: Tk scales the high-resolution
            PNG itself. All assets are optional, never prevent startup.
            """
            base = Path(__file__).resolve().parent
            for attribute, filename in (
                ('_taskbar_icon', ICON_PNG),
                ('_brand_icon', BRAND_HEADER_PNG),
                ('_brand_about_icon', BRAND_ABOUT_PNG),
            ):
                if not hasattr(self, attribute):
                    setattr(self, attribute, None)
                if getattr(self, attribute) is None:
                    try:
                        file = base / filename
                        if file.is_file():
                            setattr(self, attribute, tk.PhotoImage(file=str(file)))
                    except (tk.TclError, OSError):
                        pass
            if self._taskbar_icon is not None:
                try:
                    window.iconphoto(True, self._taskbar_icon)
                except (tk.TclError, OSError):
                    pass

        def _tip(self,widget,text):
            # Lightweight native Tk tooltip; no additional dependency.
            after_id=[None]
            popup=[None]
            def hide(event=None):
                if after_id[0] is not None:
                    try:widget.after_cancel(after_id[0])
                    except tk.TclError:pass
                    after_id[0]=None
                if popup[0] is not None:
                    popup[0].destroy(); popup[0]=None
            def show():
                after_id[0]=None
                if not widget.winfo_exists():return
                p=tk.Toplevel(widget);p.overrideredirect(True)
                p.attributes('-topmost',True)
                lab=tk.Label(p,text=text,justify='left',background='#fff9d8',
                             foreground='#222222',padx=9,pady=6,wraplength=360,
                             relief='solid',borderwidth=1)
                lab.pack()
                p.geometry(f'+{widget.winfo_rootx()+14}+{widget.winfo_rooty()+widget.winfo_height()+8}')
                popup[0]=p
            widget.bind('<Enter>',lambda e:after_id.__setitem__(0,widget.after(600,show)),add='+')
            widget.bind('<Leave>',hide,add='+')
            widget.bind('<Button-1>',hide,add='+')

        def _construct(self):
            top=ttk.Frame(self.root,padding=(16,9)); top.pack(fill='x')
            if self._brand_icon is not None:
                ttk.Label(top,image=self._brand_icon).pack(side='left',padx=(0,9))
            ttk.Label(top,text=APP_TITLE,style='PaneHeading.TLabel').pack(side='left',padx=(0,18))
            for label,action in [('Open HDF5',self.open_dialog),
                                 ('Data Info',lambda:self.popup_info('info')),
                                 ('Metadata',lambda:self.popup_info('metadata')),
                                 ('Help',self.show_help),('About',self.show_about)]:
                ttk.Button(top,text=label,command=action).pack(side='left',padx=(0,7))
            ttk.Label(top,textvariable=self.file_var,anchor='e').pack(side='right',padx=(10,0))

            nav=ttk.Frame(self.root,padding=(18,3));nav.pack(fill='x')
            self.mode_buttons={}
            for title,subtitle in [('Image Viewer','2D planes · 3D surface · export'),
                                   ('Point Query','Numerical Current and Δf at XYZ'),
                                   ('Probe Dynamics','Simulate probe motion and response')]:
                btn=ttk.Button(nav,text=f'{title}\n{subtitle}',
                               command=lambda m=title:self._set_mode(m))
                btn.pack(side='left',fill='x',expand=True,padx=(0,10))
                self.mode_buttons[title]=btn
            self._sync_mode_buttons()

            # One shared noise model; settings live in the Image Viewer's
            # numbered second section, while Point Query shows its status.

            self.content=ttk.Frame(self.root,padding=(10,0));self.content.pack(fill='both',expand=True)
            self.viewer_frame=ttk.Frame(self.content)
            self.query_frame=ttk.Frame(self.content)
            self._create_view(self.viewer_frame)
            self._create_query(self.query_frame)
            from TipVoxel_Dynamics_GUI import DynamicsPanel
            self.dynamics_frame=DynamicsPanel(self.content)
            self._set_mode('Image Viewer')
            bottom=ttk.Frame(self.root,padding=(9,5));self._bottom=bottom;bottom.pack(fill='x',side='bottom')
            # Mouse values are transient and belong at bottom-left;
            # operational warnings retain a separate, right-aligned status.
            self._bottom_hover=ttk.Label(bottom,textvariable=self.hover_var,anchor='w');self._bottom_hover.pack(side='left',fill='x',expand=True)
            self.busy=ttk.Progressbar(bottom,mode='indeterminate',length=110)
            self.busy.pack(side='right',padx=(10,2))
            self._bottom_status=ttk.Label(bottom,textvariable=self.status_var,anchor='e',width=39);self._bottom_status.pack(side='right',padx=(8,0))

        def _sync_mode_buttons(self):
            for name,button in self.mode_buttons.items():
                button.configure(style='ActiveMode.TButton' if name==self.mode_var.get()
                                 else 'OtherMode.TButton')

        def _set_mode(self,mode):
            self.mode_var.set(mode)
            self._sync_mode_buttons()
            self.viewer_frame.pack_forget();self.query_frame.pack_forget();self.dynamics_frame.pack_forget()
            target={'Image Viewer':self.viewer_frame,'Point Query':self.query_frame,'Probe Dynamics':self.dynamics_frame}[mode]
            target.pack(fill='both',expand=True)
            if hasattr(self,'_bottom_hover'):
                dynamic=mode=='Probe Dynamics'
                self._bottom_hover.configure(textvariable=self.dynamics_frame.status if dynamic else self.hover_var)
                self._bottom_status.configure(textvariable=self.dynamics_frame.status if dynamic else self.status_var)
                if dynamic:
                    self._bottom.pack_configure(before=self.content)
                    self._bottom_status.pack_forget();self.busy.pack_forget()
                elif not self._bottom_status.winfo_manager():
                    self._bottom.pack_configure(after=self.content)
                    self.busy.pack(side='right',padx=(10,2));self._bottom_status.pack(side='right',padx=(8,0))

        def _escape(self,event=None):
            if self.mode_var.get()=='Probe Dynamics':return self.dynamics_frame.handle_escape(event)
            return self._clear_marker(event)

        def _enter(self,event=None):
            if self.mode_var.get()=='Probe Dynamics' and event is not None:return self.dynamics_frame.handle_enter(event)
            if event is not None and isinstance(event.widget,ttk.Combobox):
                return
            if self.mode_var.get()=='Point Query':
                self.query_point()
            elif self.mode_var.get()=='Probe Dynamics':
                self.dynamics_frame.measure()
            else:
                self.request_plane()

        def _shortcut_export(self):
            if self.mode_var.get()=='Probe Dynamics':self.dynamics_frame.export()
            elif self.mode_var.get()=='Image Viewer':self.export_visible()

        def _create_view(self,parent):
            paned=ttk.Panedwindow(parent,orient='horizontal')
            paned.pack(fill='both',expand=True)
            outer=ttk.Frame(paned,width=330)
            paned.add(outer,weight=0)
            right=ttk.Frame(paned)
            paned.add(right,weight=1)
            scroll_canvas=tk.Canvas(outer,highlightthickness=0,width=326)
            vs=ttk.Scrollbar(outer,orient='vertical',command=scroll_canvas.yview)
            scroll_canvas.configure(yscrollcommand=vs.set)
            scroll_canvas.pack(side='left',fill='both',expand=True)
            vs.pack(side='right',fill='y')
            controls=ttk.Frame(scroll_canvas,padding=(9,7))
            win=scroll_canvas.create_window((0,0),window=controls,anchor='nw')
            controls.bind('<Configure>',lambda e:scroll_canvas.configure(scrollregion=scroll_canvas.bbox('all')))
            scroll_canvas.bind('<Configure>',lambda e:scroll_canvas.itemconfigure(win,width=e.width))
            scroll_canvas.bind('<MouseWheel>',lambda e:scroll_canvas.yview_scroll(-int(e.delta/120),'units'))
            controls.bind('<MouseWheel>',lambda e:scroll_canvas.yview_scroll(-int(e.delta/120),'units'))
            self._build_controls(controls)
            upper=ttk.Frame(right,padding=(8,4));upper.pack(fill='x')
            ttk.Label(upper,text='View:').pack(side='left',padx=(0,6))
            self.channel_checks={}
            for channel,label in (('Current','Current'),('FrequencyShift','Frequency Shift'),
                                  ('Combined','Combined')):
                check=ttk.Checkbutton(upper,text=label,variable=self.visible_channel_vars[channel],
                                      command=lambda ch=channel:self._on_view_channels_changed(ch))
                check.pack(side='left',padx=(0,12))
                self.channel_checks[channel]=check
            ttk.Checkbutton(upper,text='Linked Zoom & Pan',variable=self.link_var).pack(side='left',padx=(0,8))
            self.go_query=ttk.Button(upper,text='Open in Point Query',command=self.open_selected_query)
            self.go_query.pack(side='right')
            self.go_query.configure(state='disabled')

            actions=ttk.Frame(right,padding=(8,4));actions.pack(fill='x')
            ttk.Label(actions,text='Explore:').pack(side='left',padx=(0,8))
            self.select_button=ttk.Button(actions,text='Select Point',command=self._select_point)
            self.select_button.pack(side='left',padx=(0,6))
            ttk.Button(actions,text='Zoom In +',command=lambda:self._zoom_relative(0.75)).pack(side='left',padx=(0,6))
            ttk.Button(actions,text='Zoom Out −',command=lambda:self._zoom_relative(1.35)).pack(side='left',padx=(0,6))
            self.rectangle_button=ttk.Button(actions,text='Rectangle Zoom',command=lambda:self._toggle_interaction('ZOOM'))
            self.rectangle_button.pack(side='left',padx=(0,6))
            self.pan_button=ttk.Button(actions,text='Pan',command=lambda:self._toggle_interaction('PAN'))
            self.pan_button.pack(side='left',padx=(0,10))
            ttk.Button(actions,text='Reset View',command=self.reset_view).pack(side='left',padx=(0,6))
            ttk.Button(actions,text='Clear Marker (Esc)',command=self._clear_marker).pack(side='left',padx=(0,6))
            self._tip(self.select_button,'Select XYZ by left-clicking a data image. A marker appears where the XYZ point is within the plotted range. Esc clears it.')
            self._tip(self.rectangle_button,'Toggle rectangle zoom. Drag a rectangle on a plot to enlarge that region.\nClick again to exit zoom mode.')
            self._tip(self.pan_button,'Toggle pan mode. Drag a plot to move the visible region.\nClick again to select XYZ points.')
            manual_row=ttk.Frame(right,padding=(8,0));manual_row.pack(fill='x')
            ttk.Button(manual_row,text='Set View Limits…',command=self._manual_view_dialog).pack(side='left')

            info=ttk.Frame(right,padding=(10,2));info.pack(fill='x')
            # Reserve the upper-right for a persistent selected point (2 lines).
            selected_info=ttk.Frame(info)
            selected_info.pack(side='right',anchor='e')
            ttk.Label(selected_info,textvariable=self.selected_coords_var,
                      anchor='e',justify='right',font=('TkDefaultFont',9,'bold')).pack(anchor='e')
            ttk.Label(selected_info,textvariable=self.selected_values_var,
                      anchor='e',justify='right',font=('TkDefaultFont',9)).pack(anchor='e')
            ttk.Label(info,textvariable=self.display_var,style='PaneHeading.TLabel').pack(side='left')

            self.figure=Figure(figsize=(12,7),dpi=100,facecolor='white')
            self.canvas=FigureCanvasTkAgg(self.figure,master=right)
            self.canvas.get_tk_widget().pack(side='top',fill='both',expand=True)
            # Keep NavigationToolbar2Tk's events/state for interactive drag tools,
            # but do NOT pack it: its duplicate bottom toolbar is hidden.
            self.toolbar=CompactToolbar(self.canvas,right,pack_toolbar=False)
            self.toolbar.update()
            self._sync_interaction_buttons()
            self.canvas.mpl_connect('button_press_event',self._on_image_click)
            self.canvas.mpl_connect('motion_notify_event',self._on_mouse_motion)
            self.canvas.mpl_connect('axes_leave_event',self._on_mouse_leave)
            self.canvas.mpl_connect('figure_leave_event',self._on_mouse_leave)
            # Channel checkboxes call _on_view_channels_changed directly.

        def _collapsible(self,parent,title,expanded=False):
            outer=ttk.Frame(parent,relief='groove',padding=(5,4))
            outer.pack(fill='x',pady=(0,7))
            openvar=tk.BooleanVar(value=expanded)
            btn=ttk.Button(outer,text=('▾  ' if expanded else '▸  ')+title)
            btn.pack(fill='x')
            body=ttk.Frame(outer,padding=(7,7))
            if expanded:body.pack(fill='x')
            def toggle():
                if openvar.get():body.pack_forget();openvar.set(False);btn.configure(text='▸  '+title)
                else:body.pack(fill='x');openvar.set(True);btn.configure(text='▾  '+title)
            btn.configure(command=toggle)
            self._sections[title]=(openvar,btn,body)
            return body

        def _entry_row(self,parent,label,var,width=12):
            row=ttk.Frame(parent);row.pack(fill='x',pady=3)
            ttk.Label(row,text=label).pack(side='left')
            entry=ttk.Entry(row,textvariable=var,width=width)
            entry.pack(side='right')
            return entry

        def _dropdown(self,parent,var,values,callback):
            combo=ttk.Combobox(parent,textvariable=var,values=values,state='readonly')
            combo.pack(fill='x',pady=4)
            combo.bind('<<ComboboxSelected>>',lambda e:callback())
            return combo

        def _build_controls(self,parent):
            plane=self._collapsible(parent,'1 · Plane & Coordinates',True)
            ttk.Label(plane,text='Plane:').pack(anchor='w')
            self.plane_combobox=self._dropdown(plane,self.plane_var,['xy','xz','yz'],self._plane_changed)
            self.coord_label=ttk.Label(plane,text='Relative Z (Å)');self.coord_label.pack(anchor='w',pady=(5,0))
            crow=ttk.Frame(plane);crow.pack(fill='x')
            self.coord_entry=ttk.Entry(crow,textvariable=self.coord_var)
            self.coord_entry.pack(side='left',fill='x',expand=True)
            ttk.Button(crow,text='◀',width=3,command=lambda:self._step_coordinate(-1)).pack(side='left',padx=(5,2))
            ttk.Button(crow,text='▶',width=3,command=lambda:self._step_coordinate(1)).pack(side='left')
            self.slider=tk.Scale(plane,from_=0,to=30,resolution=.01,orient='horizontal',
                                 showvalue=False,command=self._slider_moved)
            self.slider.pack(fill='x')
            self.slider.set(0.)
            self.slider.bind('<ButtonRelease-1>',self._slider_released)
            self.bounds_label=ttk.Label(plane,text='Measured Z range not loaded')
            self.bounds_label.pack(anchor='w')
            self.extended_z_note=tk.StringVar(value='')
            ttk.Label(plane,textvariable=self.extended_z_note,wraplength=265).pack(anchor='w')
            self.update_button=ttk.Button(plane,text='Update Images',style='Primary.TButton',command=self.request_plane)
            self.update_button.pack(fill='x',pady=(9,0))

            noise_panel=self._collapsible(parent,'2 · Gaussian Noise',True)
            check=ttk.Checkbutton(noise_panel,text='Enable Gaussian Noise',
                                  variable=self.noise_var,command=self._noise_changed)
            check.pack(anchor='w',pady=(2,8))
            self._tip(check,'Adds synthetic Gaussian noise AFTER clean 3D interpolation.\n'
                             'Empirical sigma(Z) is interpolated by PCHIP.')
            ttk.Label(noise_panel,text='Noise Multiplier (0–3×):').pack(anchor='w')
            multiplier_row=ttk.Frame(noise_panel);multiplier_row.pack(fill='x',pady=(1,4))
            self.noise_multiplier_slider=tk.Scale(multiplier_row,from_=0,to=3,
                      resolution=.05,orient='horizontal',showvalue=False,
                      variable=self.noise_multiplier_var,command=self._noise_multiplier_moved)
            self.noise_multiplier_slider.pack(side='left',fill='x',expand=True)
            ttk.Label(multiplier_row,textvariable=self.noise_multiplier_label,
                      width=6).pack(side='left',padx=(4,0))
            self.noise_multiplier_slider.bind('<ButtonRelease-1>',self._noise_multiplier_released)
            ttk.Button(noise_panel,text='Reset Multiplier to 1×',
                       command=self._reset_noise_multiplier).pack(fill='x',pady=(0,6))
            ttk.Label(noise_panel,text='1× = original experimentally measured noise.',
                      wraplength=260).pack(anchor='w',pady=(0,5))
            ttk.Label(noise_panel,text='Random seed:').pack(anchor='w')
            seed_row=ttk.Frame(noise_panel);seed_row.pack(fill='x',pady=(3,7))
            self.seed_entry=ttk.Entry(seed_row,textvariable=self.seed_var,width=10)
            self.seed_entry.pack(side='left',fill='x',expand=True,padx=(0,6))
            self.seed_entry.bind('<FocusOut>',lambda e:self._apply_seed())
            self.reseed_button=ttk.Button(seed_row,text='New Realization',
                                           command=self._next_noise_seed)
            self.reseed_button.pack(side='left')
            ttk.Label(noise_panel,text='The seed determines the random noise pattern. Use the same seed to reproduce the same pattern, or change it to generate a new one.',
                      wraplength=250).pack(anchor='w',pady=(0,5))
            ttk.Label(noise_panel,textvariable=self.noise_status).pack(anchor='w')
            ttk.Label(noise_panel,text='Same noise setting applies to Image Viewer and Point Query.',
                      wraplength=250).pack(anchor='w',pady=(5,1))
            self._sync_noise_controls()

            current=self._collapsible(parent,'3 · Current',True)
            self._palette_controls(current,self.current_cmap_var,self.current_rev_var)
            ttk.Label(current,text='Current display:').pack(anchor='w')
            self._dropdown(current,self.current_scale_var,['linear','logabs'],self._current_scale_changed)
            self._range_controls(current,'Current',self.current_range_var,
                                 self.current_vmin_var,self.current_vmax_var,self.current_lock_var)
            df=self._collapsible(parent,'4 · Frequency Shift',False)
            self._palette_controls(df,self.df_cmap_var,self.df_rev_var)
            self._range_controls(df,'FrequencyShift',self.df_range_var,
                                 self.df_vmin_var,self.df_vmax_var,self.df_lock_var)
            combined=self._collapsible(parent,'5 · Combined · 3D Surface',False)
            ttk.Label(combined,text='Surface representation:').pack(anchor='w')
            for channel,text in (('FrequencyShift','Height: Δf  |  Color: Current'),
                                 ('Current','Height: Current  |  Color: Δf')):
                ttk.Radiobutton(combined,text=text,variable=self.surface_height_var,
                                value=channel,command=self._mark_surface_pending).pack(anchor='w',pady=2)
            ttk.Label(combined,text='View from corner:',font=('TkDefaultFont',9,'bold')).pack(anchor='w',pady=(9,3))
            directions=ttk.Frame(combined);directions.pack(fill='x')
            self.surface_corner_buttons={}
            for idx,az in enumerate((135,45,-135,-45)):
                button=ttk.Button(directions,
                           command=lambda a=az:self._set_surface_corner(a))
                button.grid(row=idx//2,column=idx%2,sticky='ew',padx=2,pady=2)
                self.surface_corner_buttons[az]=button
            directions.columnconfigure(0,weight=1);directions.columnconfigure(1,weight=1)
            self._sync_surface_corner_labels()
            ttk.Label(combined,textvariable=self.surface_corner_label).pack(anchor='w',pady=(3,0))
            ttk.Label(combined,text='Viewing angle:').pack(anchor='w',pady=(8,2))
            angle_group=ttk.Frame(combined);angle_group.pack(fill='x')
            for text,value in (('Low 20°','20'),('Normal 35°','35'),
                               ('High 60°','60'),('Top 90°','90')):
                ttk.Radiobutton(angle_group,text=text,variable=self.surface_elev_var,
                                value=value,command=self._mark_surface_pending).pack(anchor='w')
            ttk.Checkbutton(combined,text='Advanced camera settings',
                            variable=self.surface_advanced,
                            command=self._toggle_surface_advanced).pack(anchor='w',pady=(9,3))
            self.surface_advanced_frame=ttk.Frame(combined)
            az_entry=self._entry_row(self.surface_advanced_frame,'Azimuth (°)',self.surface_az_var)
            el_entry=self._entry_row(self.surface_advanced_frame,'Elevation (°)',self.surface_elev_var)
            for e in (az_entry,el_entry):
                e.bind('<Return>',lambda event:self._custom_surface_camera())
                e.bind('<FocusOut>',lambda event:self._custom_surface_camera())
            ttk.Label(combined,textvariable=self.surface_status_var,
                      wraplength=260).pack(anchor='w',pady=(7,3))
            action_row=ttk.Frame(combined);action_row.pack(fill='x',pady=(2,4))
            ttk.Button(action_row,text='Reset Camera',
                       command=self._reset_surface_settings).pack(side='left',fill='x',expand=True)
            output=self._collapsible(parent,'6 · PNG Export',True)
            ttk.Label(output,text='Export region:').pack(anchor='w')
            self._dropdown(output,self.export_scope_var,['Full Image','Current Zoom'],lambda:None)
            self.export_visible_button=ttk.Button(output,text='Export Visible PNGs',command=self.export_visible)
            self.export_visible_button.pack(fill='x',pady=(7,4))
            self.export_all_button=ttk.Button(output,text='Export All 3 PNGs',command=self.export_gui)
            self.export_all_button.pack(fill='x')
            self.export_one_button=ttk.Button(
                output,text='Export Visible as One PNG',command=self.export_one_png)
            self.export_one_button.pack(fill='x',pady=(5,0))
            ttk.Button(output,text='Reset Defaults',command=self.reset_defaults).pack(fill='x',pady=(7,0))
            self._enable_exports(False)

        def _custom_surface_camera(self):
            self.surface_corner_label.set('Selected: Custom camera')
            self._mark_surface_pending()

        def _surface_config(self):
            config=SurfaceConfig(self.surface_height_var.get(),
                     float(self.surface_elev_var.get()),float(self.surface_az_var.get()))
            config.validate()
            return config

        def _mark_surface_pending(self):
            # Camera / mapping controls apply immediately, like 2D color controls.
            if self._suspend_render or self.clean_plane is None:
                return
            self._render_cached()

        def _sync_surface_corner_labels(self):
            names={'xy':('X','Y'),'xz':('X','Z'),'yz':('Y','Z')}.get(
                        self.plane_var.get(),('X','Y'))
            a,b=names
            labels={-135:f'{a}min, {b}min',-45:f'{a}max, {b}min',
                    45:f'{a}max, {b}max',135:f'{a}min, {b}max'}
            for angle,button in self.surface_corner_buttons.items():
                button.configure(text=labels[angle])
            try:
                current=float(self.surface_az_var.get())
            except ValueError:
                current=None
            if current in labels:
                self.surface_corner_label.set('Selected: '+labels[current])
            else:
                self.surface_corner_label.set('Selected: Custom camera')

        def _set_surface_corner(self,azimuth):
            self.surface_az_var.set(str(azimuth))
            self._sync_surface_corner_labels()
            self._mark_surface_pending()

        def _toggle_surface_advanced(self):
            if self.surface_advanced.get():
                self.surface_advanced_frame.pack(fill='x',pady=4)
            else:
                self.surface_advanced_frame.pack_forget()

        def _reset_surface_settings(self):
            self.surface_height_var.set('Current')
            self.surface_elev_var.set('35')
            self.surface_az_var.set('-135')
            self._sync_surface_corner_labels()
            self._mark_surface_pending()

        def _noise_multiplier_moved(self,value=None):
            k=round(float(self.noise_multiplier_var.get())*20)/20
            self.noise_multiplier_label.set(f'{k:.2f}×')

        def _noise_multiplier_released(self,event=None):
            self.noise_multiplier_var.set(round(self.noise_multiplier_var.get()*20)/20)
            self._noise_multiplier_moved()
            self._sync_noise_controls()
            self._mark_query_pending()
            self._render_cached()  # all visible 2D and 3D panels update together

        def _reset_noise_multiplier(self):
            self.noise_multiplier_var.set(1.0)
            self._noise_multiplier_released()

        def _palette_controls(self,parent,var,reverse):
            ttk.Label(parent,text='Color palette:').pack(anchor='w')
            menu_btn=ttk.Menubutton(parent,textvariable=var)
            menu=tk.Menu(menu_btn,tearoff=False)
            for category,items in PALETTES.items():
                submenu=tk.Menu(menu,tearoff=False)
                for title,name in items:
                    submenu.add_command(label=title,command=lambda n=name,v=var:self._select_palette(v,n))
                menu.add_cascade(label=category,menu=submenu)
            menu_btn['menu']=menu;menu_btn.pack(fill='x',pady=3)
            ttk.Checkbutton(parent,text='Reverse Colors',variable=reverse,
                            command=self._render_cached).pack(anchor='w')
            preview=tk.Canvas(parent,height=16,highlightthickness=0)
            preview.pack(fill='x',pady=(3,6))
            def redraw(*_):
                if not preview.winfo_exists():return
                try:
                    cmap=_palette(var.get(),reverse.get())
                    preview.delete('all')
                    width=max(1,preview.winfo_width())
                    for i in range(64):
                        rgb=cmap(i/63.)
                        col='#%02x%02x%02x'%tuple(int(round(q*255)) for q in rgb[:3])
                        preview.create_rectangle(i*width/64,0,(i+1)*width/64+1,16,
                                                 fill=col,outline=col)
                except (KeyError,ValueError):pass
            preview.bind('<Configure>',redraw)
            var.trace_add('write',redraw);reverse.trace_add('write',redraw)

        def _select_palette(self,var,name):
            var.set(name)
            self._render_cached()

        def _range_controls(self,parent,channel,modevar,vminvar,vmaxvar,lockvar):
            ttk.Label(parent,text='Color Range:').pack(anchor='w')
            self._dropdown(parent,modevar,['auto','percentile','manual'],
                           lambda:self._range_changed(channel))
            lo=self._entry_row(parent,'Min',vminvar)
            hi=self._entry_row(parent,'Max',vmaxvar)
            for entry in (lo,hi):
                entry.bind('<Return>',lambda e:self._render_cached())
                entry.bind('<FocusOut>',lambda e:self._render_cached())
            def sync(*_):
                state='normal' if modevar.get()=='manual' else 'disabled'
                lo.configure(state=state);hi.configure(state=state)
            modevar.trace_add('write',sync);sync()
            checkbox=ttk.Checkbutton(parent,text='Lock Color Scale',variable=lockvar,
                                     command=lambda:self._toggle_lock(channel))
            checkbox.pack(anchor='w',pady=(5,0))
            self._tip(checkbox,'Hold current displayed color limits while changing Z.\n'
                                      'Lock is independent for Current and Δf.')

        def _range_changed(self,channel):
            # An explicit range-mode change supersedes the previous captured lock.
            self._locked_limits[channel]=None
            (self.current_lock_var if channel=='Current' else self.df_lock_var).set(False)
            self._render_cached()

        def _current_scale_changed(self):
            # A locked linear-I range has different units than log10(|I|).
            self._locked_limits['Current']=None
            self.current_lock_var.set(False)
            self._render_cached()

        def _toggle_lock(self,channel):
            var=self.current_lock_var if channel=='Current' else self.df_lock_var
            if not var.get():
                self._locked_limits[channel]=None;self._render_cached();return
            if self.clean_plane is None or self._shown_current is None:
                var.set(False);return
            try:
                settings=self._visual_settings()
                if channel=='Current':
                    shown,_=transform_current(self._shown_current,settings.current_scale)
                    rng=finite_limits(shown,settings.current_range,
                                      settings.current_vmin,settings.current_vmax)
                else:
                    rng=finite_limits(self._shown_df,settings.df_range,
                                      settings.df_vmin,settings.df_vmax)
                self._locked_limits[channel]=rng
                self._render_cached()
            except Exception as exc:
                var.set(False)
                self._locked_limits[channel]=None
                self._show_exception(exc)

        def _mark_image_pending(self):
            if self._suppress_stale or self.axes is None:return
            self._dirty=True
            self._enable_exports(False)
            self.display_var.set('Changes not applied — press Update Images')
            self._mark_query_pending()

        def _enable_exports(self,enabled):
            state='normal' if enabled else 'disabled'
            for name in ('export_visible_button','export_all_button','export_one_button'):
                if hasattr(self,name):getattr(self,name).configure(state=state)

        def _create_query(self,parent):
            # Controlled max width; full-screen 4K never stretches sparse fields.
            self.query_center=ttk.Frame(parent)
            self.query_center.place(relx=.5,y=22,anchor='n',width=1020,height=540)
            parent.bind('<Configure>',lambda e:self.query_center.place_configure(
                width=min(1080,max(640,e.width-44)),
                height=max(440,min(610,e.height-40))))
            title=ttk.Frame(self.query_center,padding=(15,12));title.pack(fill='x')
            ttk.Label(title,text='Point Query',style='PaneHeading.TLabel').pack(anchor='w')
            ttk.Label(title,text='Evaluate Current and Frequency Shift at arbitrary XYZ coordinates.').pack(anchor='w')
            ttk.Label(title,textvariable=self.noise_status).pack(anchor='w',pady=(5,0))
            columns=ttk.Frame(self.query_center);columns.pack(fill='both',expand=True)
            columns.columnconfigure(0,weight=2)
            columns.columnconfigure(1,weight=3)
            left=ttk.LabelFrame(columns,text='Coordinates',padding=18)
            right=ttk.LabelFrame(columns,text='Results',padding=18)
            left.grid(row=0,column=0,sticky='nsew',padx=(0,8))
            right.grid(row=0,column=1,sticky='nsew',padx=(8,0))
            self.query_bounds_vars={}
            for axis,title,var in [('x','X coordinate (Å)',self.point_x),
                                   ('y','Y coordinate (Å)',self.point_y),
                                   ('z','Relative Z (Å)',self.point_z)]:
                ttk.Label(left,text=title).pack(anchor='w',pady=(9,2))
                ent=ttk.Entry(left,textvariable=var,font=('TkDefaultFont',13))
                ent.pack(fill='x')
                hint=tk.StringVar(value='No data loaded')
                self.query_bounds_vars[axis]=hint
                ttk.Label(left,textvariable=hint).pack(anchor='w')
            ttk.Button(left,text='Query Point',style='Primary.TButton',command=self.query_point).pack(fill='x',pady=(20,8))
            ttk.Button(left,text='Copy all results',command=self.copy_result).pack(fill='x')
            self._point_query_card(right,'Current','nA')
            self._point_query_card(right,'FrequencyShift','Hz')
            ttk.Label(right,textvariable=self.point_fresh_var,wraplength=480).pack(anchor='w',pady=(8,4))
            self.point_detail=tk.Text(right,height=9,width=42,wrap='word',relief='flat')
            self.point_detail.pack(fill='both',expand=True,pady=4)
            self.point_detail.configure(state='disabled')
            # Kept for compatibility with previous program users/test hooks.
            self.point_results=self.point_detail

        def _point_query_card(self,parent,channel,unit):
            frm=ttk.Frame(parent,padding=(2,9));frm.pack(fill='x')
            title='Current' if channel=='Current' else 'Frequency Shift'
            ttk.Label(frm,text=f'{title} ({unit})').pack(anchor='w')
            value=tk.StringVar(value='—')
            setattr(self,'point_'+('current' if channel=='Current' else 'df')+'_value',value)
            ttk.Label(frm,textvariable=value,style='BigValue.TLabel').pack(anchor='w')
            ttk.Button(frm,text=f'Copy {title}',command=lambda c=channel:self.copy_single(c)).pack(anchor='e')
            ttk.Separator(parent,orient='horizontal').pack(fill='x',pady=3)

        def _mark_query_pending(self):
            if self._suppress_stale:return
            if self.last_point_result:
                self._point_dirty=True
                self.point_fresh_var.set('Previous result — coordinates or noise changed; press Query Point.')

        def _show_exception(self,exc):
            self.status_var.set(f'Error: {exc}')
            messagebox.showerror('AFM–STM DataTool',str(exc),parent=self.root)

        def load_file(self,path):
            if self.dynamics_frame.busy:
                self.status_var.set('Finish the dynamics operation first.');return
            try:
                with CleanDataReader(path) as r:
                    axes={k:v.copy() for k,v in r.axes.items()}
                    attrs={k:_decode_attr(r.h5.attrs.get(k,'missing')) for k in ('resonance_frequency','resonance_frequency_unit','oscillation_amplitude','oscillation_amplitude_unit') if k in r.h5.attrs}
                if self.dynamics_frame.ready and len(self.dynamics_frame._measurements)>1 and not messagebox.askokcancel('Change dataset?','The current simulation history will be cleared. Export results first if you want to keep them.',parent=self.root):return
                with self._work_lock:
                    self.latest_request+=1
                    self._pending=None
                self.path=Path(path).resolve()
                self.axes=axes
                self._xy_slider_upper=None
                for name in ('x','y','z'):
                    grid=axes[name]
                    hint=(f'{grid[0]:.6g}–{grid[-1]:.6g} Å' if name!='z' else
                          f'Measured: {grid[0]:.6g}–{grid[-1]:.6g} Å; queries < 1000 Å')
                    self.query_bounds_vars[name].set(hint)
                self.noise_profiles=None
                self.clean_plane=None
                self._surface_snapshot=None
                self._shown_current=None;self._shown_df=None
                self._zoom_bounds=None
                self._locked_limits={'Current':None,'FrequencyShift':None}
                self.current_lock_var.set(False);self.df_lock_var.set(False)
                self.last_point_result='';self._last_query=None;self._last_selected_xyz=None
                self._crosshairs=[];self._marker_outlines=[]
                self._reset_selected_text()
                self._on_mouse_leave()
                self.point_current_value.set('—');self.point_df_value.set('—')
                self.point_detail.configure(state='normal')
                self.point_detail.delete('1.0','end')
                self.point_detail.configure(state='disabled')
                self.point_fresh_var.set('Enter XYZ coordinates and select Query Point.')
                self.go_query.configure(state='disabled')
                self._mark_query_pending()
                self.file_var.set(self.path.name)
                self.dynamics_frame.dataset_changed(self.path,axes,attrs)
                self.plane_var.set('xy')
                self._suppress_stale=True
                self.coord_var.set(f"{float(axes['z'][0]):.9g}")
                self._suppress_stale=False
                self._plane_changed()
            except Exception as exc:self._show_exception(exc)

        def open_dialog(self):
            if self.dynamics_frame.busy:
                self.status_var.set('Finish the dynamics operation first.');return
            selected=filedialog.askopenfilename(title='Open clean AFM–STM HDF5',
                   filetypes=[('HDF5 files','*.h5 *.hdf5'),('All files','*.*')],parent=self.root)
            if selected:self.load_file(selected)

        def _sync_z_slider(self, value: float, reset=False):
            """Expand XY slider by tens up to 3x measured span, never to 616 Å.

            A manually entered value outside the slider is still rendered, but
            the note explicitly distinguishes it from the capped thumb.
            """
            zaxis=self.axes['z']
            zlo,zhi=float(zaxis[0]),float(zaxis[-1])
            if reset or self._xy_slider_upper is None:
                self._xy_slider_upper=zhi
            cap=min(MAX_RELATIVE_Z_A - 1e-3, zlo + 3.0*(zhi-zlo))
            if value>self._xy_slider_upper and self._xy_slider_upper < cap:
                extended=math.ceil(value/10.0)*10.0
                self._xy_slider_upper=min(cap,max(self._xy_slider_upper,extended))
            upper=self._xy_slider_upper
            step=float(np.median(np.diff(zaxis)))
            self.slider.configure(from_=zlo,to=upper,resolution=step)
            self.slider.set(min(max(value,zlo),upper))
            self._slider_pending=None
            self.bounds_label.configure(text=(f'Measured Z: {zlo:.6g}–{zhi:.6g} Å  |  '
                                              f'Slider: {zlo:.6g}–{upper:.6g} Å'))
            if value>upper:
                self.extended_z_note.set(
                    f'Entered Z = {value:.9g} Å (outside slider; slider capped at {upper:.6g} Å).')
            elif value>zhi:
                self.extended_z_note.set('Above measured Z: last clean plane + new noise.')
            else:
                self.extended_z_note.set('')

        def _plane_changed(self,*_):
            plane=self.plane_var.get()
            self._sync_surface_corner_labels()
            axis={'xy':'z','xz':'y','yz':'x'}[plane]
            self.coord_label.configure(text={'xy':'Relative Z (Å)','xz':'Y (Å)','yz':'X (Å)'}[plane])
            if self.axes is None:return
            grid=self.axes[axis]
            step=float(np.median(np.diff(grid)))
            self._suppress_stale=True
            try:
                try:v=float(self.coord_var.get())
                except ValueError:v=float(grid[0])
                if (not np.isfinite(v) or v<float(grid[0]) or
                        (plane!='xy' and v>float(grid[-1])) or
                        (plane=='xy' and v>=MAX_RELATIVE_Z_A)):
                    v=float(grid[0])
                self.coord_var.set(f'{v:.9g}')
                if plane=='xy':
                    self._sync_z_slider(v)
                else:
                    self.slider.configure(from_=float(grid[0]),to=float(grid[-1]),resolution=step)
                    self.slider.set(float(grid[np.argmin(np.abs(grid-v))]))
                    self._slider_pending=None
                    self.bounds_label.configure(text=f'Measured {axis.upper()}: {grid[0]:.6g}–{grid[-1]:.6g} Å')
                    self.extended_z_note.set('')
            finally:self._suppress_stale=False
            if self.clean_plane is not None and self.clean_plane.plane!=plane:
                self._zoom_bounds=None
            if self.path is not None:self.request_plane()

        def _step_coordinate(self,direction):
            if self.axes is None:return
            plane=self.plane_var.get()
            grid=self.axes[{'xy':'z','xz':'y','yz':'x'}[plane]]
            try:v=float(self.coord_var.get())
            except ValueError:v=float(grid[0])
            step=float(np.median(np.diff(grid)))
            end=float(grid[-1]) if plane!='xy' else MAX_RELATIVE_Z_A - 1e-3
            v=float(np.clip(v+direction*step,float(grid[0]),end))
            self.coord_var.set(f'{v:.9g}')
            if plane=='xy':
                self._sync_z_slider(v)
            else:
                self.slider.set(float(grid[np.argmin(np.abs(grid-v))]))
                self._slider_pending=None
            self.request_plane()

        def _slider_moved(self,value):
            self._slider_pending=value

        def _slider_released(self,event=None):
            if self._slider_pending is not None:
                self.coord_var.set(f'{float(self._slider_pending):.9g}')
                self._slider_pending=None
                self.request_plane()

        def _sync_slider_after_entry(self,plane,val):
            """Update slider only for a VALID newly applied typed coordinate."""
            self._suppress_stale=True
            try:
                if plane=='xy':
                    self._sync_z_slider(val)
                else:
                    grid=self.axes[{'xz':'y','yz':'x'}[plane]]
                    self.slider.set(float(grid[np.argmin(np.abs(grid-val))]))
                    self._slider_pending=None
            finally:self._suppress_stale=False

        def request_plane(self):
            if self.path is None or self.axes is None:return
            try:
                plane=self.plane_var.get()
                axis={'xy':'z','xz':'y','yz':'x'}[plane]
                val=float(self.coord_var.get())
                if plane=='xy':
                    validate_extended_z(val,self.axes['z'])
                else:
                    axis_bracket(self.axes[axis],val)
                self._sync_slider_after_entry(plane,val)
                self._requested_display=(plane,val)
                if self.clean_plane is not None and self.clean_plane.plane==plane and abs(self.clean_plane.coordinate-val)<=1e-12:
                    with self._work_lock:
                        self.latest_request+=1;self._pending=None
                    self._render_cached();return
                with self._work_lock:
                    self.latest_request+=1
                    request=self.latest_request
                    self._pending=(request,self.path,plane,val)
                    if not self._active_worker:
                        self._active_worker=True
                        threading.Thread(target=self._worker_loop,daemon=True).start()
                self._dirty=True;self._enable_exports(False)
                self.status_var.set(f'Reading {plane.upper()} at {val:.9g} Å…')
                self.display_var.set(f'Loading {plane.upper()} …')
                self.busy.start(14)
            except Exception as exc:self._show_exception(exc)

        def _worker_loop(self):
            while True:
                with self._work_lock:
                    task=self._pending;self._pending=None
                    if task is None:self._active_worker=False;return
                generation,path,plane,val=task
                try:
                    with CleanDataReader(path) as r:data=r.plane(plane,val)
                    self._results.put((generation,data,None))
                except Exception as exc:self._results.put((generation,None,exc))

        def _poll_worker(self):
            if self._closing:return
            try:
                while True:
                    generation,data,exc=self._results.get_nowait()
                    if generation!=self.latest_request:continue
                    self.busy.stop()
                    if exc is not None:self._show_exception(exc)
                    else:
                        self.clean_plane=data
                        self._surface_snapshot=None
                        self._render_cached()
            except queue.Empty:pass
            self.root.after(60,self._poll_worker)

        def _visual_settings(self):
            def opt(v):return None if not v.strip() else float(v)
            return VisualSettings(current_cmap=self.current_cmap_var.get(),
                   df_cmap=self.df_cmap_var.get(),current_reverse=self.current_rev_var.get(),
                   df_reverse=self.df_rev_var.get(),combined_palette=self.combined_palette_var.get(),
                   combined_reverse=self.combined_rev_var.get(),current_scale=self.current_scale_var.get(),
                   current_range=self.current_range_var.get(),df_range=self.df_range_var.get(),
                   current_vmin=opt(self.current_vmin_var.get()),
                   current_vmax=opt(self.current_vmax_var.get()),
                   df_vmin=opt(self.df_vmin_var.get()),df_vmax=opt(self.df_vmax_var.get()))

        def _effective_settings(self):
            settings=self._visual_settings()
            if self._locked_limits['Current'] is not None:
                lo,hi=self._locked_limits['Current']
                settings=replace(settings,current_range='manual',current_vmin=lo,current_vmax=hi)
            if self._locked_limits['FrequencyShift'] is not None:
                lo,hi=self._locked_limits['FrequencyShift']
                settings=replace(settings,df_range='manual',df_vmin=lo,df_vmax=hi)
            settings.validate()
            return settings

        def _seed(self):
            seed=int(self.seed_var.get());_validate_seed(seed);return seed

        def _sync_noise_controls(self):
            if hasattr(self,'reseed_button'):
                self.reseed_button.configure(state='normal' if self.noise_var.get() else 'disabled')
                self.seed_entry.configure(state='normal' if self.noise_var.get() else 'disabled')
            if hasattr(self,'noise_multiplier_slider'):
                self.noise_multiplier_slider.configure(state='normal' if self.noise_var.get() else 'disabled')
            self.noise_status.set(('WITH NOISE · seed ' + self.seed_var.get() +
                                   f' · {self.noise_multiplier_var.get():.2f}×')
                                  if self.noise_var.get() else 'WITHOUT NOISE')

        def _noise_changed(self):
            self._sync_noise_controls()
            self._mark_query_pending()
            self._render_cached()

        def _apply_seed(self):
            self._sync_noise_controls()
            if self.noise_var.get():
                self._mark_query_pending()
                self._render_cached()

        def _next_noise_seed(self):
            try:
                seed=self._seed()
                if seed==_U64_MASK:raise DataToolError('Maximum seed reached.')
                self.seed_var.set(str(seed+1))
                self._apply_seed()
            except Exception as exc:self._show_exception(exc)

        def _visible_channels(self):
            """Read the three checkboxes in canonical, reproducible panel order."""
            return tuple(ch for ch in ('Current','FrequencyShift','Combined')
                         if self.visible_channel_vars[ch].get())

        def _set_visible_channels(self, channels):
            """Internal helper for controlled view transitions and GUI tests."""
            selected=tuple(channels)
            if not selected or len(set(selected))!=len(selected) or not set(selected).issubset(
                    {'Current','FrequencyShift','Combined'}):
                raise DataToolError('At least one valid image channel must be selected.')
            for ch,var in self.visible_channel_vars.items():
                var.set(ch in selected)
            self._render_cached()

        def _on_view_channels_changed(self, changed_channel):
            if not self._visible_channels():
                self.visible_channel_vars[changed_channel].set(True)
                self.status_var.set('At least one image channel must remain selected.')
                return
            self._render_cached()

        def _interaction_mode(self):
            """Matplotlib _Mode.NONE is an Enum and is TRUTHY: never use bool(mode)."""
            return getattr(getattr(self.toolbar,'mode',None),'name','NONE')

        def _sync_interaction_buttons(self):
            mode=self._interaction_mode()
            self.rectangle_button.configure(text='Rectangle Zoom (ON)' if mode=='ZOOM' else 'Rectangle Zoom')
            self.pan_button.configure(text='Pan (ON)' if mode=='PAN' else 'Pan')
            self.select_button.configure(text='Select Point (ON)' if mode=='NONE' else 'Select Point',
                                         style='Primary.TButton' if mode=='NONE' else 'TButton')
            if mode=='ZOOM':
                self.status_var.set('Rectangle zoom: drag to select a region. Select Point to pick XYZ.')
            elif mode=='PAN':
                self.status_var.set('Pan: drag to move the image. Select Point to pick XYZ.')

        def _select_point(self):
            """Exit whichever Matplotlib drag mode is active."""
            mode=self._interaction_mode()
            if mode=='ZOOM':self.toolbar.zoom()
            elif mode=='PAN':self.toolbar.pan()
            self._sync_interaction_buttons()
            self.status_var.set('Select Point: click a data image to mark an XYZ coordinate.')

        def _toggle_interaction(self,target):
            if target=='ZOOM':
                self.toolbar.zoom()
            elif target=='PAN':
                self.toolbar.pan()
            else:
                raise ValueError('Unknown image-interaction mode.')
            self._sync_interaction_buttons()

        def _zoom_relative(self, factor):
            """Incremental zoom around the current visible center in Å.

            Linked mode updates every visible axis. Unlinked mode acts only on
            the first visible axis; interactive rectangle zoom and pan can be
            applied independently with their native Matplotlib controls.
            """
            if not self._selected_axes or self.clean_plane is None:
                return
            factor=float(factor)
            if not np.isfinite(factor) or factor<=0:
                raise ValueError('Zoom factor must be positive and finite.')
            ax=self._selected_axes[0]
            x0,x1=ax.get_xlim(); y0,y1=ax.get_ylim()
            xc=(x0+x1)/2.0; yc=(y0+y1)/2.0
            hx=abs(x1-x0)*factor/2.0
            hy=abs(y1-y0)*factor/2.0
            bounds=clamp_view_box((xc-hx,xc+hx,yc-hy,yc+hy),self.clean_plane)
            self._apply_view_limits(bounds)

        def _apply_view_limits(self, bounds, source_axes=None):
            """One bounded view pathway for zoom buttons, rectangle, manual, pan."""
            if self.clean_plane is None:return
            bounds=clamp_view_box(bounds,self.clean_plane)
            self._syncing_limits=True
            try:
                targets=(self._selected_axes if self.link_var.get() or source_axes is None
                         else [source_axes])
                for ax in targets:
                    ax.set_xlim(bounds[0],bounds[1])
                    ax.set_ylim(bounds[2],bounds[3])
                self._zoom_bounds=bounds
            finally:
                self._syncing_limits=False
            self.canvas.draw_idle()

        def _manual_view_dialog(self):
            """Physical axes limits; currently selected 2D viewport is the default."""
            if self.clean_plane is None:
                self.status_var.set('Load a plane before setting view limits.')
                return
            clean=self.clean_plane
            name1,name2={'xy':('X','Y'),'xz':('X','Z'),'yz':('Y','Z')}[clean.plane]
            data_bounds=plane_data_limits(clean)
            if self._selected_axes:
                source=self._selected_axes[0]
                try:
                    current=clamp_view_box((*source.get_xlim(),*source.get_ylim()),clean)
                except DataToolError:
                    current=data_bounds
            else:
                current=data_bounds
            pop=tk.Toplevel(self.root)
            pop.title(f'Set View Limits · {clean.plane.upper()}')
            pop.resizable(False,False)
            pop.transient(self.root)
            frm=ttk.Frame(pop,padding=14);frm.pack(fill='both',expand=True)
            ttk.Label(frm,text=f'{clean.plane.upper()} View Limits (Å)',
                      font=('TkDefaultFont',11,'bold')).pack(anchor='w',pady=(0,7))
            vars_=[tk.StringVar(value=f'{n:.9g}') for n in current]
            for i,(axis,bound) in enumerate(((name1,'min'),(name1,'max'),
                                              (name2,'min'),(name2,'max'))):
                row=ttk.Frame(frm);row.pack(fill='x',pady=3)
                ttk.Label(row,text=f'{axis} {bound} (Å)',width=14).pack(side='left')
                ttk.Entry(row,textvariable=vars_[i],width=16).pack(side='right')
            ttk.Label(frm,text=(f'Measured {name1}: {data_bounds[0]:.6g}–{data_bounds[1]:.6g} Å; '
                        f'{name2}: {data_bounds[2]:.6g}–{data_bounds[3]:.6g} Å'),
                      wraplength=340).pack(anchor='w',pady=(7,9))
            def apply():
                try:
                    bounds=tuple(float(v.get()) for v in vars_)
                    if not np.isfinite(bounds).all() or bounds[0]>=bounds[1] or bounds[2]>=bounds[3]:
                        raise DataToolError('Enter finite min < max for each axis.')
                    if any((bounds[0]<data_bounds[0],bounds[1]>data_bounds[1],
                            bounds[2]<data_bounds[2],bounds[3]>data_bounds[3])):
                        raise DataToolError('View limits must stay within the measured coordinate ranges.')
                    self._apply_view_limits(bounds)
                    pop.destroy()
                except Exception as exc:
                    messagebox.showerror('Invalid view limits',str(exc),parent=pop)
            buttons=ttk.Frame(frm);buttons.pack(fill='x',pady=(4,0))
            ttk.Button(buttons,text='Apply View',command=apply).pack(side='left')
            ttk.Button(buttons,text='Full View',command=lambda:(self.reset_view(),pop.destroy())).pack(side='left',padx=(8,0))
            ttk.Button(buttons,text='Cancel',command=pop.destroy).pack(side='right')
            pop.bind('<Return>',lambda event:apply())
            pop.bind('<Escape>',lambda event:pop.destroy())
            pop.grab_set()

        def _clear_marker(self, event=None):
            """Remove the selected crosshair without deleting numerical results."""
            had_marker=self._last_selected_xyz is not None or bool(self._crosshairs)
            self._last_selected_xyz=None
            for artist in (*self._crosshairs,*self._marker_outlines):
                try:
                    artist.remove()
                except (ValueError,AttributeError):
                    pass
            self._crosshairs=[];self._marker_outlines=[]
            self._reset_selected_text()
            if hasattr(self,'go_query'):
                self.go_query.configure(state='disabled')
            if had_marker:
                self.status_var.set('Marker cleared.')
            self.canvas.draw_idle()

        def _reset_selected_text(self):
            self.selected_coords_var.set('Selected Point: none — click an image')
            self.selected_values_var.set('')

        def _show_selected_text(self,x,y,z,clean,noisy,seed=None,multiplier=None):
            """Persistent selected XYZ and its correct active channel values."""
            active=noisy if noisy is not None else clean
            mode=(f'WITH NOISE · seed {seed} · {_multiplier_text(multiplier if multiplier is not None else self.noise_multiplier_var.get())}×'
                  if noisy is not None else 'WITHOUT NOISE')
            self.selected_coords_var.set(
                f'Selected Point: X={x:.5f}, Y={y:.5f}, Z={z:.5f} Å')
            self.selected_values_var.set(
                f'Current={format_display_number(active["Current"])} nA  |  '
                f'Δf={format_display_number(active["FrequencyShift"])} Hz  |  {mode}')

        def _refresh_selected_text(self):
            """Keep fixed point values consistent after noise/seed changes.

            Reuse the previously queried *clean* point; noise is recomputed
            only from saved empirical sigma and the active deterministic seed.
            This does not mutate the Point Query result or physical HDF5.
            """
            if self._last_selected_xyz is None:
                self._reset_selected_text()
                return
            x,y,z=self._last_selected_xyz
            query=self._last_query
            if query is None or (x,y,z)!=tuple(query[:3]):
                self.selected_coords_var.set(f'Selected Point: X={x:.5f}, Y={y:.5f}, Z={z:.5f} Å')
                self.selected_values_var.set('Numerical values unavailable — Query Point to refresh')
                return
            clean=query[3]
            if self._shown_noise:
                if self.noise_profiles is None:
                    self.selected_values_var.set('Noise profile loading — values pending')
                    return
                noisy,_=scaled_noise_point(clean,x,y,z,self.noise_profiles,self._shown_seed,self._shown_noise_multiplier)
                self._show_selected_text(x,y,z,clean,noisy,self._shown_seed,self._shown_noise_multiplier)
            else:
                self._show_selected_text(x,y,z,clean,None)

        def _on_mouse_leave(self,event=None):
            self.hover_var.set('Mouse Position: move over an image to inspect values.')

        def _layout_for_channels(self,channels):
            return visible_panel_layout(channels)

        def _render_cached(self,force_surface=False):
            if self.clean_plane is None or self._closing or self._suspend_render:return
            if self._requested_display is not None:
                plane,val=self._requested_display
                if self.clean_plane.plane!=plane or abs(self.clean_plane.coordinate-val)>1e-12:
                    return
            try:
                settings=self._effective_settings()
                noise=self.noise_var.get()
                seed=self._seed() if noise else DEFAULT_SEED
                multiplier=validate_noise_multiplier(self.noise_multiplier_var.get())
                surface_config=self._surface_config()
                if noise:
                    if self.noise_profiles is None:
                        with CleanDataReader(self.path) as r:self.noise_profiles=r.noise_profiles()
                    profiles=(noise_profiles_at_z(self.noise_profiles,
                              self.clean_plane.coordinate,float(self.axes['z'][-1]))
                              if self.clean_plane.plane=='xy' else self.noise_profiles)
                    cur,df=scaled_noise_plane(self.clean_plane,profiles,seed,
                                              multiplier)
                else:
                    cur,df=self.clean_plane.current,self.clean_plane.df
                self._shown_current,self._shown_df=cur,df
                self._shown_noise,self._shown_seed=noise,seed
                self._shown_noise_multiplier=multiplier
                self.figure.clear()
                channels=self._visible_channels()
                layout=self._layout_for_channels(channels)
                self._selected_axes=[];self._axes_channel={}
                self._syncing_limits=True
                for channel in channels:
                    rect=layout[channel]
                    cb_ax=self.figure.add_axes(rect['cb']) if 'cb' in rect else None
                    if channel=='Combined':
                        # No independent 3D refresh state: the same current slice,
                        # noise realization, palettes and camera apply as 2D.
                        self._surface_snapshot=(self.clean_plane,cur,df,settings,
                                                surface_config,noise,seed,
                                                multiplier)
                        self._surface_pending=False
                        self.surface_status_var.set('3D view updates automatically.')
                        ax=self.figure.add_axes(rect['ax'],projection='3d')
                        render_surface_panel(self.figure,cur,df,self.clean_plane,
                              settings,surface_config,axes=ax,colorbar_axis=cb_ax,
                              compact_colorbar=len(channels)==3,noisy=noise,seed=seed,
                              noise_multiplier=multiplier)
                        # 3D is intentionally NOT a 2D zoom/pan/select-point target.
                        continue
                    content=cur if channel=='Current' else df
                    plot_ax=self.figure.add_axes(rect['ax'])
                    ax=render_panel(self.figure,channel,content,self.clean_plane,
                                    settings,noise,seed,axes=plot_ax,colorbar_axis=cb_ax,
                                    compact_colorbar=(len(channels)==3),noise_multiplier=multiplier)
                    self._selected_axes.append(ax)
                    self._axes_channel[ax]=channel
                    if self._zoom_bounds is not None:
                        x0,x1,y0,y1=clamp_view_box(self._zoom_bounds,self.clean_plane)
                        ax.set_xlim(x0,x1);ax.set_ylim(y0,y1)
                self._syncing_limits=False
                for ax in self._selected_axes:
                    ax.callbacks.connect('xlim_changed',lambda a:self._on_limits_changed(a))
                    ax.callbacks.connect('ylim_changed',lambda a:self._on_limits_changed(a))
                marker_outside_z=self._draw_crosshairs()
                self._refresh_selected_text()
                self.canvas.draw_idle()
                label={'xy':'Z','xz':'Y','yz':'X'}[self.clean_plane.plane]
                extrapolated=(self.clean_plane.plane=='xy' and
                              self.clean_plane.coordinate>float(self.axes['z'][-1]))
                self.display_var.set(f'Displayed: {self.clean_plane.plane.upper()} · {label} = '
                                     f'{self.clean_plane.coordinate:.9g} Å · '
                                     f'{"WITH NOISE · seed "+str(seed)+" · "+_multiplier_text(multiplier)+"×" if noise else "WITHOUT NOISE"}'
                                     + (' · SYNTHETIC Z EXTENSION' if extrapolated else ''))
                if marker_outside_z:
                    zlo,zhi=map(float,(self.clean_plane.vertical[0],self.clean_plane.vertical[-1]))
                    self.status_var.set(
                        f'Marker hidden: Z outside {zlo:g}–{zhi:g} Å.')
                else:
                    self.status_var.set(f'View updated — {self.path.name}')
                # Recoloring may occur while the coordinate ENTRY is edited;
                # never incorrectly mark the old plane as newly applied.
                try:
                    draft=float(self.coord_var.get())
                    same=(self.plane_var.get()==self.clean_plane.plane and
                          abs(draft-self.clean_plane.coordinate)<=1e-12)
                except ValueError:
                    same=False
                self._shown_settings=replace(settings)
                self._shown_surface_config=surface_config
                self._dirty=not same
                self._enable_exports(same)
                if not same:
                    self.display_var.set('Changes not applied — press Update Images')
            except Exception as exc:
                self._dirty=True
                self._enable_exports(False)
                self.status_var.set(f'Preview not updated: {exc}')

        def _on_limits_changed(self,ax):
            if self._syncing_limits or self.clean_plane is None or ax not in self._selected_axes:return
            lim=(*ax.get_xlim(),*ax.get_ylim())
            try:
                bounds=clamp_view_box(lim,self.clean_plane)
            except DataToolError:
                return
            self._apply_view_limits(bounds,source_axes=ax)

        def reset_view(self):
            self._zoom_bounds=None
            if not self._selected_axes or self.clean_plane is None:return
            x0,x1,y0,y1=plane_data_limits(self.clean_plane)
            self._syncing_limits=True
            try:
                for ax in self._selected_axes:
                    ax.set_xlim(x0,x1);ax.set_ylim(y0,y1)
            finally:self._syncing_limits=False
            self.canvas.draw_idle()

        def _map_plane_xy_to_xyz(self,px,py):
            if self.clean_plane is None:raise DataToolError('No plane is loaded.')
            p=self.clean_plane.plane
            f=self.clean_plane.coordinate
            return (px,py,f) if p=='xy' else (px,f,py) if p=='xz' else (f,px,py)

        def _draw_crosshairs(self):
            """Draw the saved XYZ marker only where the plotted plane contains it.

            XZ/YZ plots deliberately show measured Z only. Plotting an external
            marker (e.g. Z=90 Å on a 0–30 Å slice) auto-expands Matplotlib's
            axes and makes the unmeasured area look blank. Keep the selected
            point and its numerical values, but do not draw that marker there.
            Returns True if the marker is hidden specifically for this reason.
            """
            self._crosshairs=[];self._marker_outlines=[]
            if self._last_selected_xyz is None or self.clean_plane is None:return False
            x,y,z=self._last_selected_xyz
            plane=self.clean_plane.plane
            if plane in ('xz','yz'):
                zlo,zhi=map(float,(self.clean_plane.vertical[0],self.clean_plane.vertical[-1]))
                if not zlo <= z <= zhi:
                    return True
            pos=(x,y) if plane=='xy' else (x,z) if plane=='xz' else (y,z)
            for ax in self._selected_axes:
                # Two perfectly aligned line artists produce a thin white
                # outline around a vivid red +, visible on every palette.
                outline=ax.plot([pos[0]],[pos[1]],marker='+',color='white',
                                markersize=13,markeredgewidth=4.1,
                                linestyle='none',zorder=19)[0]
                marker=ax.plot([pos[0]],[pos[1]],marker='+',color='#E62E37',
                               markersize=13,markeredgewidth=2.2,
                               linestyle='none',zorder=20)[0]
                self._marker_outlines.append(outline)
                self._crosshairs.append(marker)
            return False

        def _on_image_click(self,event):
            if (self.clean_plane is None or self.path is None or event.inaxes not in self._selected_axes
                    or event.xdata is None or event.ydata is None
                    or getattr(event,'button',1) not in (1,None)
                    or self._interaction_mode()!='NONE'):
                return
            try:
                x,y,z=self._map_plane_xy_to_xyz(float(event.xdata),float(event.ydata))
                with CleanDataReader(self.path) as r:
                    vals=r.point(x,y,z)
                    profiles=r.noise_profiles() if self.noise_var.get() else None
                    if profiles is not None:
                        profiles=noise_profiles_at_z(profiles,z,float(r.axes['z'][-1]))
                noisy,sigma=(scaled_noise_point(vals,x,y,z,profiles,self._seed(),self.noise_multiplier_var.get())
                             if self.noise_var.get() else (None,None))
                self._last_selected_xyz=(x,y,z)
                self._suppress_stale=True
                self.point_x.set(f'{x:.12g}')
                self.point_y.set(f'{y:.12g}')
                self.point_z.set(f'{z:.12g}')
                self._suppress_stale=False
                self._set_point_results(x,y,z,vals,noisy,sigma)
                self.go_query.configure(state='normal')
                self._render_cached()
                self.status_var.set('Point selected — press Esc to clear marker.')
            except DataToolError as exc:self.status_var.set(str(exc))
            except Exception as exc:self._show_exception(exc)

        def _on_mouse_motion(self,event):
            if (self.clean_plane is None or event.inaxes not in self._selected_axes
                    or event.xdata is None or event.ydata is None):
                self._on_mouse_leave()
                return
            try:
                px,py=float(event.xdata),float(event.ydata)
                x,y,z=self._map_plane_xy_to_xyz(px,py)
                cur=bilinear_plane_value(self.clean_plane.current,
                         self.clean_plane.horizontal,self.clean_plane.vertical,px,py)
                df=bilinear_plane_value(self.clean_plane.df,
                         self.clean_plane.horizontal,self.clean_plane.vertical,px,py)
                if self._shown_noise:
                    if self.noise_profiles is None:return
                    profiles=noise_profiles_at_z(self.noise_profiles,z,float(self.axes['z'][-1]))
                    new,_=scaled_noise_point({'Current':cur,'FrequencyShift':df},
                                            x,y,z,profiles,self._shown_seed,self._shown_noise_multiplier)
                    cur,df=new['Current'],new['FrequencyShift']
                self.hover_var.set(f'Mouse Position: X={x:.3f}  Y={y:.3f}  Z={z:.3f} Å  |  '
                                   f'Current={format_display_number(cur)} nA  |  Δf={format_display_number(df)} Hz')
            except (DataToolError,IndexError,ValueError):return

        def open_selected_query(self):
            if self._last_selected_xyz is not None:
                self._set_mode('Point Query')

        def _set_point_results(self,x,y,z,clean,noisy,sigma):
            self._point_dirty=False
            self._last_query=(x,y,z,dict(clean),dict(noisy) if noisy is not None else None,
                              dict(sigma) if sigma is not None else None)
            active=noisy if noisy is not None else clean
            self._show_selected_text(x,y,z,clean,noisy,self._seed() if noisy is not None else None)
            self.point_current_value.set(format_display_number(active["Current"]))
            self.point_df_value.set(format_display_number(active["FrequencyShift"]))
            self.last_point_result=_point_message(x,y,z,clean,noisy,sigma,
                                                   float(self.axes['z'][-1]) if self.axes is not None else None)
            self.point_detail.configure(state='normal')
            self.point_detail.delete('1.0','end')
            self.point_detail.insert('1.0',_point_message(x,y,z,clean,noisy,sigma,
                float(self.axes['z'][-1]) if self.axes is not None else None,display=True))
            self.point_detail.configure(state='disabled')
            note=('Above measured Z: synthetic extension of last clean plane.'
                  if self.axes is not None and z>float(self.axes['z'][-1]) else '')
            self.point_fresh_var.set((note+'  ' if note else '') +
                  ('Noise-added values shown above; clean values in detail.' if noisy is not None
                   else ('Clean boundary values shown.' if note else 'Clean interpolated values shown.')))

        def query_point(self):
            if self.path is None:
                self._show_exception(DataToolError('Open an HDF5 file first.'));return
            try:
                x,y,z=(float(v.get()) for v in (self.point_x,self.point_y,self.point_z))
                with CleanDataReader(self.path) as r:
                    vals=r.point(x,y,z)
                    profiles=r.noise_profiles() if self.noise_var.get() else None
                    if profiles is not None:
                        profiles=noise_profiles_at_z(profiles,z,float(r.axes['z'][-1]))
                noisy,sigma=(scaled_noise_point(vals,x,y,z,profiles,self._seed(),self.noise_multiplier_var.get())
                              if self.noise_var.get() else (None,None))
                self._set_point_results(x,y,z,vals,noisy,sigma)
                self._last_selected_xyz=(x,y,z)
                if self.clean_plane is not None:self._render_cached()
                self.status_var.set('Point query completed.')
            except Exception as exc:self._show_exception(exc)

        def copy_result(self):
            if not self.last_point_result or self._point_dirty:
                self.status_var.set('Query Point again before copying a result.');return
            self.root.clipboard_clear();self.root.clipboard_append(self.last_point_result)
            self.status_var.set('Results copied.')

        def copy_single(self,channel):
            if self._last_query is None or self._point_dirty:
                self.status_var.set('Query Point again before copying a result.');return
            x,y,z,clean,noisy,sigma=self._last_query
            values=noisy if noisy is not None else clean
            unit='nA' if channel=='Current' else 'Hz'
            self.root.clipboard_clear()
            self.root.clipboard_append(f'{values[channel]:.12g} {unit}')
            self.status_var.set('Single result copied.')

        def _export(self,visible):
            if self.clean_plane is None or self._dirty:
                self._show_exception(DataToolError('Update Images before exporting.'));return
            try:
                settings=self._shown_settings
                settings.validate()
                channels=self._visible_channels() if visible else ('Current','FrequencyShift','Combined')
                zoom=None
                if self.export_scope_var.get()=='Current Zoom':
                    zoom=self._zoom_bounds
                    if zoom is None:
                        raise DataToolError('Choose Zoom/Pan first, or select Full Image.')
                default=self.path.parent/'TipVoxel_1_1_exports'
                default.mkdir(parents=True,exist_ok=True)
                clean,cur,df=self.clean_plane,self._shown_current,self._shown_df
                noise,seed,multiplier=self._shown_noise,self._shown_seed,self._shown_noise_multiplier
                surface_cfg=self._shown_surface_config
                folder=filedialog.askdirectory(title='Choose PNG export directory',initialdir=str(default),parent=self.root)
                if not folder:return
                paths=export_pngs(clean,cur,df,settings,noise,seed,Path(folder),
                        channels=channels,zoom_bounds=zoom,surface_config=surface_cfg,
                        noise_multiplier=multiplier)
                messagebox.showinfo('PNG export','Saved PNGs:\n'+'\n'.join(str(p) for p in paths),parent=self.root)
                self.status_var.set(f'Exported {len(paths)} PNG(s) to {folder}')
            except Exception as exc:self._show_exception(exc)

        def export_visible(self):self._export(visible=True)
        def export_gui(self):self._export(visible=False)

        def export_one_png(self):
            """Export the visible Current/Δf/3D panels as one figure."""
            if self.clean_plane is None or self._dirty:
                self._show_exception(DataToolError('Update Images before exporting.'))
                return
            try:
                settings=self._shown_settings
                channels=self._visible_channels()
                zoom=None
                if self.export_scope_var.get()=='Current Zoom':
                    if self._zoom_bounds is None:
                        raise DataToolError('Choose Zoom/Pan first, or select Full Image.')
                    zoom=self._zoom_bounds
                default=self.path.parent/'TipVoxel_1_1_exports'
                default.mkdir(parents=True,exist_ok=True)
                clean,cur,df=self.clean_plane,self._shown_current,self._shown_df
                noise,seed,multiplier=self._shown_noise,self._shown_seed,self._shown_noise_multiplier
                surface_cfg=self._shown_surface_config
                per_panel=None
                if zoom is not None:
                    per_panel={self._axes_channel[ax]:
                               (*ax.get_xlim(),*ax.get_ylim())
                               for ax in self._selected_axes}
                initial=build_export_filename(clean,channels,noise,seed,multiplier,surface_cfg)
                initial=_unique_output_paths(default,[Path(initial).stem])[0].name
                filename=filedialog.asksaveasfilename(
                    title='Export Visible as One PNG',initialdir=str(default),
                    initialfile=initial,defaultextension='.png',
                    filetypes=[('PNG images','*.png')],parent=self.root)
                if not filename:return
                result=export_visible_composite_png(
                    clean,cur,df,settings,noise,seed,Path(filename),channels,
                    surface_config=surface_cfg,zoom_bounds=zoom,
                    view_bounds_by_channel=per_panel,noise_multiplier=multiplier)
                self.status_var.set(f'Exported combined PNG: {result.name}')
                messagebox.showinfo('PNG export',f'Saved one PNG:\n{result}',parent=self.root)
            except Exception as exc:
                self._show_exception(exc)

        def popup_info(self,which):
            if self.path is None:
                self._show_exception(DataToolError('Open an HDF5 first.'));return
            try:
                with CleanDataReader(self.path) as r:
                    contents=r.data_info() if which=='info' else r.metadata()
                pop=tk.Toplevel(self.root);pop.title('Data Info' if which=='info' else 'Metadata')
                pop.geometry('830x570')
                frame=ttk.Frame(pop,padding=10);frame.pack(fill='both',expand=True)
                text=tk.Text(frame,wrap='none')
                sy=ttk.Scrollbar(frame,orient='vertical',command=text.yview)
                sx=ttk.Scrollbar(frame,orient='horizontal',command=text.xview)
                text.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
                sy.pack(side='right',fill='y');sx.pack(side='bottom',fill='x')
                text.pack(fill='both',expand=True)
                text.insert('1.0',contents);text.configure(state='disabled')
                ttk.Button(pop,text='Copy to Clipboard',command=lambda:self._copy_text(contents)).pack(pady=(0,9))
            except Exception as exc:self._show_exception(exc)

        def _copy_text(self,contents):
            self.root.clipboard_clear();self.root.clipboard_append(contents)
            self.status_var.set('Text copied to clipboard.')

        def show_combined_legend(self):
            try:
                palette=self.combined_palette_var.get();reverse=self.combined_rev_var.get()
                pop=tk.Toplevel(self.root)
                pop.title('Combined Current–Frequency Shift — Color Legend')
                fig=Figure(figsize=(5.3,3.3),dpi=110)
                FigureCanvasAgg(fig)
                ax=fig.add_axes([.18,.19,.72,.65])
                ax.imshow(combined_legend(palette,reverse),origin='lower',aspect='auto',extent=[0,1,0,1])
                ax.set_xlabel('Frequency Shift Δf (low → high)')
                ax.set_ylabel('|Current| (low → high)')
                ax.set_xticks([0,1],['Low','High'])
                ax.set_yticks([0,1],['Low','High'])
                canvas=FigureCanvasTkAgg(fig,master=pop)
                canvas.get_tk_widget().pack(fill='both',expand=True)
                canvas.draw()
            except Exception as exc:self._show_exception(exc)

        def show_help(self):
            text=f'''{APP_TITLE} — 3D AFM/STM Data Visualization and Analysis

IMAGE VIEWER
Choose XY/XZ/YZ, enter a physical coordinate and Update Images.
For XY and XYZ Point Query, relative Z may exceed the final recorded plane
(up to but not including 1000 Å). Beyond the last measured Z, both channels
use their last CLEAN XY image, then add new XYZ-seeded noise when enabled.
The last measured noise sigma is held constant. These higher planes are
synthetic extensions, not measured data. XZ/YZ views retain measured Z axes.
Choose Current / Frequency Shift / Combined with three View checkboxes.\nAt least one channel must remain selected.
Linked Zoom & Pan keeps the visible physical region aligned between images.
Use Zoom In / Zoom Out for incremental scaling, Rectangle Zoom to drag a box,
Set View Limits for manual X/Y/Z view ranges, Pan to drag within the measured
coordinate limits, and Reset View to restore the full area. XZ/YZ use auto
aspect and may show axes at unequal screen scales, unlike equal-aspect XY.
Click an active tool again
before selecting points, or click Select Point. The bottom toolbar is hidden.
Hover for clean interpolated values; with noise on, noise is sampled after interpolation.
Click an image to select XYZ; a red marker with white outline appears
on all visible panels. Selected Point and both signal values stay at the
upper-right until another selection or Esc. The bottom-left Mouse Position
updates live under the cursor and clears when the pointer leaves a plot.
Esc only clears the marker; saved Point Query results are retained.
Open in Point Query shows detailed numerical values.
New coordinates must be applied before PNG export (Changes not applied warning).

COLOR
Current/Δf: 16 native Matplotlib palettes, Reverse, Auto, Percentile,
Manual limits, and independent Lock Color Scale. Log Current is display-only.
When finite display values are exactly constant, automatic/percentile color
bars show one color and one value. Manual ranges remain unchanged. A constant
3D height has one tick; varying heights use adaptive ticks. GUI physical
values use seven significant digits; copied/CLI results retain prior precision.
Combined is a 3D Surface: one measured channel sets the vertical SIGNAL
axis (not topography), and the other supplies its color scale. Choose one
of four viewing corners and a Low/Normal/High/Top angle, or enter advanced
azimuth/elevation. Mouse rotation is disabled. Changes to 3D settings or
noise automatically update the visible 3D surface and exported PNGs.

NOISE
Noise uses separate empirical sigma(Z) profiles and PCHIP interpolation,
then an independent seeded Gaussian value at the requested 3D coordinate.
Same XYZ/channel/seed gives the same noise sample. The Noise Multiplier
scales the experimental standard deviation from 0× to 3× (default 1×).
The same multiplier applies to Current and Δf, with distinct native sigmas.
The seed determines the random pattern; reuse it to reproduce the pattern,
or change it for a new realization. The current noise realization is kept
when changing the multiplier. Titles record the applied multiplier and seed;
noise disabled is shown as No noise. Higher-Z XY planes are labeled synthetic.
Clean data are read only.

EXPORT
Visible exports save one PNG per displayed panel; All 3 saves three.
Export Visible as One PNG saves the displayed panels together in one figure.
Full Image uses the whole measured plane; Current Zoom preserves 2D zoom
and pan, while the 3D surface keeps its currently selected camera angle.
All PNGs are 300 DPI and never silently overwritten. Filenames identify
panels, plane, coordinate, noise (N multiplier, S seed), and 3D mapping/camera
when applicable. Example: Current_XY_Z0_N1.00_S2026.png.
PNG Software, Creation Time and JSON Description metadata record the
actual exported ranges, palette, scale, camera and other applied settings.
Metadata can be read with Pillow; external editors may strip it.

KEYS
PROBE DYNAMICS
Initialize a run, set target XYZ and dwell, then Move & Measure or Hold.
Instrument settings require a reset. Pending entries do not change active run data.
Z time constant is the first-order scanner response constant (63.2% of a step after one time constant).
Current is equilibrium at actual XYZ; PLL readout is dynamic.
No temporal noise or current amplifier response.
History lists target XYZ. Plots shows recorded samples (not continuous trajectories).
Open Z-Step Demo opens an independent run with user-selected sampling interval.
The demo uses the entered settings, even if not applied to the main run.
Zoom Area, Pan and mouse-wheel zoom are bounded; Reset View restores all panels.
Time axes are linked; signal axes are independent. PNG export uses the full view.
Manual Z step: initialize (10,10,1) Å, target (10,10,3) Å, dwell 50 ms.
Drift example: (0.50,-0.25,0.10) Å/s with 1000 ms dwell (CoPc dataset).
Export Results lets you choose CSV + JSON and one or more full-view 300 DPI PNGs.
Target is the requested position; Scanner Z is before drift. Actual includes scanner response and drift.
Equilibrium (map) is the frequency shift at actual XYZ; PLL readout is the simulated phase-locked loop output.
Tracking error is PLL Δf readout minus equilibrium Δf. Dwell is the simulated time before recording.
Fit Y fits the visible drawn signal segments without changing the time limits. Fixed reference lines do not force a wider fit. No extra samples are generated.
Markers appear when at most 30 samples are visible: open circles = initialization; filled circles = measurements.
Connecting lines are visual guides, not extra measurements. Cursor readout is an axis coordinate.
The default export folder is TipVoxel_1_1_exports/Probe_Dynamics beside the HDF5.
Browse opens the nearest existing directory; the last successful destination is remembered until dataset change or exit.
See docs/Probe_Dynamics.md and docs/Python_API.md.

Ctrl+O: Open HDF5   Ctrl+S: Export Image or Results   Enter: Update/Query/Measure\nEsc: Clear image marker (numerical results are preserved)

The first displayed Z is the dataset's Zmin, NOT absolute tip–sample separation.
For CLI examples and installation instructions see README.md.''' 
            self._text_popup('Help',text)

        def show_about(self):
            pop=tk.Toplevel(self.root)
            pop.title(f'About {APP_TITLE}')
            pop.geometry('625x310')
            pop.resizable(False,False)
            self._apply_window_icon(pop)
            frm=ttk.Frame(pop,padding=22)
            frm.pack(fill='both',expand=True)
            head=ttk.Frame(frm);head.pack(fill='x',pady=(0,14))
            about_logo = self._brand_about_icon or self._brand_icon
            if about_logo is not None:
                ttk.Label(head,image=about_logo).pack(side='left',padx=(0,15))
            identity=ttk.Frame(head);identity.pack(side='left',fill='x',expand=True)
            ttk.Label(identity,text=APP_TITLE,style='PaneHeading.TLabel').pack(anchor='w')
            ttk.Label(identity,text='3D AFM/STM Data Visualization and Analysis').pack(anchor='w',pady=(4,0))
            ttk.Separator(frm).pack(fill='x',pady=(0,14))
            ttk.Label(frm,text='Software development: Yunus E. Dogan').pack(anchor='w',pady=3)
            ttk.Label(frm,text='Probe dynamics model: Surya Prakash Reddy Mandalreddy').pack(anchor='w',pady=3)
            ttk.Label(frm,text='Contact: yunus.dogan@yale.edu').pack(anchor='w',pady=3)
            ttk.Button(frm,text='Close',command=pop.destroy).pack(side='bottom',anchor='e')
            pop.transient(self.root)
            pop.focus_set()

        def _text_popup(self,title,content):
            pop=tk.Toplevel(self.root)
            pop.title(title);pop.geometry('740x520')
            frm=ttk.Frame(pop,padding=14);frm.pack(fill='both',expand=True)
            txt=tk.Text(frm,wrap='word')
            txt.pack(fill='both',expand=True)
            txt.insert('1.0',content);txt.configure(state='disabled')

        def reset_defaults(self):
            self._suspend_render=True
            self._suppress_stale=True
            try:
                for var,value in ((self.current_cmap_var,'magma'),(self.df_cmap_var,'viridis'),
                     (self.combined_palette_var,'blue_red'),(self.current_rev_var,False),
                     (self.df_rev_var,False),(self.combined_rev_var,False),
                     (self.current_scale_var,'linear'),(self.current_range_var,'auto'),
                     (self.df_range_var,'auto'),(self.current_vmin_var,''),(self.current_vmax_var,''),
                     (self.df_vmin_var,''),(self.df_vmax_var,''),(self.noise_var,True),
                     (self.seed_var,str(DEFAULT_SEED)),(self.noise_multiplier_var,1.0),
                     (self.current_lock_var,False),
                     (self.df_lock_var,False),(self.plane_var,'xy'),
                     (self.export_scope_var,'Full Image'),(self.link_var,True)):
                    var.set(value)
                self._locked_limits={'Current':None,'FrequencyShift':None}
                self._zoom_bounds=None
                self._xy_slider_upper=None
                self.coord_var.set(f"{float(self.axes['z'][0]):.9g}" if self.axes is not None else '0')
            finally:
                self._suspend_render=False
                self._suppress_stale=False
            for channel,var in self.visible_channel_vars.items():var.set(True)
            self._select_point()
            self._reset_surface_settings()
            self._surface_snapshot=None
            self._noise_multiplier_moved()
            self._sync_noise_controls()
            if self.axes is not None:self._plane_changed()

        def close(self):
            if self._closing:return
            self._closing=True
            self.dynamics_frame.shutdown(self.root.destroy)

    if sys.platform == 'win32':
        # Give the Windows taskbar a stable identity for TipVoxel instead of
        # grouping our GUI as an anonymous pythonw.exe window.
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                f'YunusE.Dogan.TipVoxel.{APP_VERSION}')
        except (AttributeError,OSError):
            pass
    root=tk.Tk()
    app=ToolGUI(root)
    if _test_hook is not None:
        root.after(1000,lambda:_test_hook(app))
    root.mainloop()
    return app


def main(argv=None):
    parser=create_parser()
    args=parser.parse_args(argv)
    try:
        ncoord=sum(v is not None for v in (args.x,args.y,args.z))
        if args.gui and (args.info or args.metadata or ncoord):
            raise DataToolError('--gui must not be combined with -i/-I or coordinates.')
        if args.gui or (not args.info and not args.metadata and ncoord==0):
            _validate_seed(args.seed)
            # The GUI is an interactive noise-on viewer by default; CLI remains
            # clean unless --noise is explicitly requested. GUI can uncheck noise.
            launch_gui(args.file, _settings_from_args(args), True,args.seed,
                       startup_noise_multiplier=validate_noise_multiplier(args.noise_multiplier))
        else:
            cli_main(args)
    except (DataToolError,OSError,ValueError,KeyError) as exc:
        _console_print('ERROR:',exc,file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    sys.exit(main())
