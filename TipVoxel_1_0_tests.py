#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Automated numerical/CLI/rendering tests for TipVoxel 1.0.

Creates ONLY small synthetic HDF5 files in a temporary directory; does NOT
require the user's ~1 GiB HDF5 or alter their real data. No GUI display needed.
Run: py TipVoxel_1_0_tests.py
"""
from __future__ import annotations

import importlib.util
import locale
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import h5py
import numpy as np

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / 'TipVoxel_1_0.py'
spec = importlib.util.spec_from_file_location('afm_stm_tool',SCRIPT)
tool = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tool
spec.loader.exec_module(tool)


# SHA256 of normalized ASTs for mathematical functions in the validated 1.0 baseline.
RELEASE_1_0_CORE_HASHES={'axis_bracket': 'd92e41743529dcb496aca8736351c44a52ffe0bd4b1cb129223398e47e193208', 'weighted_pair': '99d13ae329051231c76b81f8a1f1bee24fe8ddcd497eb61311734841b847173a', '_open_validate': '758bd03313f9d781d6c95f68a04d79c76502fc05597c977c9f654c72f1c2beb7', 'pchip_sigma': '45f400db74fe8f7fc394bf13cee7ae1c75f15ea76dbe7681d407ae925c65075e', 'gaussian_at_coordinates': '83361d9fccbc503356395abbc9cf3272dad53c645b0a4dbe8dbff85df08142ff', 'add_noise_to_plane': 'b60779d45ddcae61935fda8af2d77a8943bd3b5c52b7395c10457e58f19b959a', 'add_noise_to_point': '80a189a0245d4d99cbec41901affaf1bff7e3d2a454955f23c202def4429c508', 'combined_hsv': '7901b52a0a1ab07223a89ac885cbe3d911c95a82766924df2616b30af574dbd0', 'combined_legend': 'f84c8c2b7148188be0c996c3fc7d3ce85dd57770cfc611ebfc9b3b2f938160be', 'bilinear_plane_value': '12a2884636b36e971f41c5d5a6ab6973199da83f9e1e33f2bb6980c83e737bc3', 'finite_limits': '4c9e9a226985c8b43ae5ea297ec81810b3daf5f306cd2c4c9a4e7f39ca40d052', 'transform_current': 'b4cabd5f072305ef8313d98d47b3097c5e4f4099b074ba2ba86f1f57ba646d58', 'panel_color_data': '1c89ccdc7f5aefc015a316cfd1e391012a13c29b17ecc9518601530219ebcd8a'}

def make_h5(path: Path):
    # Purposefully non-symmetric X/Y dimensions & different magnitudes:
    # catches erroneous [x,y,z], transpose, and plane reversal.
    x = np.arange(5, dtype=np.float64) * .1
    y = np.arange(6, dtype=np.float64) * .1
    z = np.arange(7, dtype=np.float64) * .01
    yy,xx,zz = np.meshgrid(y,x,z,indexing='ij')
    c = (1.3 + 2.0*xx + 5.0*yy + 7.0*zz + 11.0*xx*yy +
         13.0*xx*zz + 17.0*yy*zz + 19.0*xx*yy*zz).astype(np.float32)
    df = (-4.2 + 29.0*xx - 3.0*yy + 2.0*zz - 6.0*xx*yy -
          7.0*xx*zz + 8.0*yy*zz + 1.2*xx*yy*zz).astype(np.float32)
    with h5py.File(path,'w') as f:
        for key,array in [('x',x),('y',y),('z',z),('Current',c),('FrequencyShift',df)]:
            f.create_dataset(key,data=array)
        for ch,scale in [('Current',.01),('FrequencyShift',.04)]:
            f.create_dataset(f'Noise/{ch}/zMeasured',data=[0,.02,.04,.06])
            f.create_dataset(f'Noise/{ch}/sigmaMeasured',data=[scale,scale*2,scale*3,scale*4])
        f.attrs['axis_order']='y, x, z'
        f.attrs['data_description']='Clean continuous Current and Frequency Shift'
        f.attrs['current_min']=float(c.min())
        f.attrs['current_max']=float(c.max())
        f.attrs['frequency_shift_min']=float(df.min())
        f.attrs['frequency_shift_max']=float(df.max())
        f.attrs['system']='Synthetic orientation test'
    return x,y,z,c,df


class TestAFMSTMTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix='afm-stm-tool-')
        cls.path=Path(cls.tmp.name)/'synthetic.h5'
        cls.x,cls.y,cls.z,cls.c,cls.df=make_h5(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_palette_catalog_exact_16(self):
        self.assertEqual(len(tool.PALETTE_NAMES),16)
        self.assertEqual(tool.effective_palette_name('RdBu_r',True),'RdBu')
        for palette in tool.PALETTE_NAMES:
            for reverse in (False,True):
                color=tool._palette(palette,reverse)(0.5)
                self.assertTrue(np.isfinite(color).all())

    def test_exact_grid_float32_bits(self):
        with tool.CleanDataReader(self.path) as r:
            for iy,ix,iz in [(0,0,0),(2,4,5),(5,1,6),(3,0,1)]:
                p=r.point(self.x[ix],self.y[iy],self.z[iz])
                for name,src in [('Current',self.c),('FrequencyShift',self.df)]:
                    self.assertEqual(np.float32(p[name]).tobytes(),src[iy,ix,iz].tobytes())

    def test_all_plane_orientations(self):
        with tool.CleanDataReader(self.path) as r:
            pxy=r.plane('xy',self.z[3]); pxz=r.plane('xz',self.y[2]); pyz=r.plane('yz',self.x[4])
            self.assertEqual(pxy.current.shape,(6,5))
            self.assertEqual(pxz.current.shape,(7,5))
            self.assertEqual(pyz.current.shape,(7,6))
            np.testing.assert_array_equal(pxy.current,self.c[:,:,3])
            np.testing.assert_array_equal(pxz.current,self.c[2,:,:].T)
            np.testing.assert_array_equal(pyz.current,self.c[:,4,:].T)
            np.testing.assert_array_equal(pxy.df,self.df[:,:,3])
            np.testing.assert_array_equal(pxz.df,self.df[2,:,:].T)
            np.testing.assert_array_equal(pyz.df,self.df[:,4,:].T)

    def test_offgrid_linear_plane_interpolation_each_axis(self):
        with tool.CleanDataReader(self.path) as r:
            pxy=r.plane('xy',.015)
            pxz=r.plane('xz',.25)
            pyz=r.plane('yz',.15)
            np.testing.assert_allclose(pxy.current,
                   (self.c[:,:,1].astype(float)+self.c[:,:,2].astype(float))*.5,atol=1e-6,rtol=0)
            np.testing.assert_allclose(pxz.current,
                   (self.c[2,:,:].astype(float)+self.c[3,:,:].astype(float)).T*.5,atol=1e-6,rtol=0)
            np.testing.assert_allclose(pyz.current,
                   (self.c[:,1,:].astype(float)+self.c[:,2,:].astype(float)).T*.5,atol=1e-6,rtol=0)

    def test_trilinear_analytic_and_nearest_not_used(self):
        def f(x,y,z):
            return 1.3+2*x+5*y+7*z+11*x*y+13*x*z+17*y*z+19*x*y*z
        with tool.CleanDataReader(self.path) as r:
            for x,y,z in [(.035,.123,.015),(.4,.5,.06),(.198,.297,.043),(.001,.002,.0008)]:
                p=r.point(x,y,z)
                self.assertAlmostEqual(p['Current'],f(x,y,z),delta=2e-7)
            self.assertNotAlmostEqual(r.point(.035,.123,.015)['Current'],float(self.c[1,0,1]),places=5)

    def test_noisy_archived_hdf5_is_rejected(self):
        bad=Path(self.tmp.name)/'noisy_archived.h5'
        make_h5(bad)
        with h5py.File(bad,'r+') as f:
            f.attrs['data_description']='Noisy Current and Frequency Shift'
        with self.assertRaises(tool.DataToolError):
            with tool.CleanDataReader(bad):
                pass

    def test_outside_rejected_except_upper_z_extension(self):
        with tool.CleanDataReader(self.path) as r:
            for xyz in [(-.05,.1,.02),(.42,.1,.02),(.2,-.01,.01),
                        (.2,.1,-.01),(.2,.1,1000),(.2,.1,3000),
                        (.2,.1,float('nan')), (.2,.1,float('inf'))]:
                with self.assertRaises(tool.DataToolError):r.point(*xyz)
            for height in [-.1,1000,2500,float('nan')]:
                with self.assertRaises(tool.DataToolError):r.plane('xy',height)
            with self.assertRaises(tool.DataToolError):r.plane('xz',.51)
            with self.assertRaises(tool.DataToolError):r.plane('yz',.42)

    def test_upper_z_continues_last_clean_planes_but_not_last_noise(self):
        with tool.CleanDataReader(self.path) as r:
            last=r.plane('xy',float(self.z[-1]))
            profiles=r.noise_profiles()
            for height in [.061,35.,42.,58.,67.,73.,82.,90.,105.,616.,999.999]:
                up=r.plane('xy',height)
                self.assertEqual(up.coordinate,height)
                np.testing.assert_array_equal(up.current,last.current)
                np.testing.assert_array_equal(up.df,last.df)
                self.assertEqual(float(up.zcoords),height)
                at=r.point(.2,.3,height)
                at_last=r.point(.2,.3,float(self.z[-1]))
                for channel in tool.CHANNELS:
                    self.assertEqual(float(at[channel]),float(at_last[channel]))
            p35=r.plane('xy',35.)
            p42=r.plane('xy',42.)
            c35,d35=tool.add_noise_to_plane(p35,profiles,2026)
            c42,d42=tool.add_noise_to_plane(p42,profiles,2026)
            self.assertFalse(np.array_equal(c35,c42))
            self.assertFalse(np.array_equal(d35,d42))
            np.testing.assert_array_equal(tool.add_noise_to_plane(p35,profiles,2026)[0],c35)
            np.testing.assert_array_equal(tool.add_noise_to_plane(p35,profiles,2026)[1],d35)
            for name,img,clean in [('Current',c35,p35.current),
                                   ('FrequencyShift',d35,p35.df)]:
                s=float(tool.pchip_sigma(35.,*profiles[name]))
                self.assertEqual(s,float(profiles[name][1][-1]))
                self.assertAlmostEqual(float(img[3,2]),
                    float(clean[3,2])+s*float(tool.gaussian_at_coordinates(.2,.3,35.,name,2026)),places=12)
                point=r.point(.2,.3,35.)
                noisy,sigmas=tool.add_noise_to_point(point,.2,.3,35.,profiles,2026)
                self.assertEqual(sigmas[name],s)
                self.assertAlmostEqual(float(noisy[name]),float(img[3,2]),places=12)

    def test_high_z_noise_sigma_at_data_boundary_even_if_calibration_extends_farther(self):
        # A noise profile with a later calibration point must NOT silently
        # change sigma above the cube's measured Z upper boundary.
        profiles={
          'Current':(np.asarray((0.,.06,50.)),np.asarray((.03,.07,.90))),
          'FrequencyShift':(np.asarray((0.,.06,50.)),np.asarray((.04,.08,1.20))),
        }
        self.assertIs(tool.noise_profiles_at_z(profiles,.06,.06),profiles)
        extended=tool.noise_profiles_at_z(profiles,35.,.06)
        self.assertEqual(float(tool.pchip_sigma(616.,*extended['Current'])),.07)
        self.assertEqual(float(tool.pchip_sigma(616.,*extended['FrequencyShift'])),.08)
        self.assertNotEqual(float(tool.pchip_sigma(35.,*profiles['Current'])),.07)
        with tool.CleanDataReader(self.path) as r:
            p35=r.plane('xy',35.)
            p42=r.plane('xy',42.)
        n35,_=tool.add_noise_to_plane(p35,extended,2026)
        n42,_=tool.add_noise_to_plane(p42,extended,2026)
        self.assertFalse(np.array_equal(n35,n42))

    def test_extended_z_png_and_cli_readonly(self):
        filebytes=self.path.read_bytes()
        dest=Path(self.tmp.name)/'higher_z_exports'
        result=subprocess.run([sys.executable,str(SCRIPT),'-f',str(self.path),
            '-z','35','--noise','--output-dir',str(dest)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(len(list(dest.glob('*.png'))),3)
        point=subprocess.run([sys.executable,str(SCRIPT),'-f',str(self.path),
            '-x','.2','-y','.3','-z','616','--noise'],capture_output=True,text=True)
        self.assertEqual(point.returncode,0,point.stderr)
        self.assertIn('Above measured Z',point.stdout)
        bad=subprocess.run([sys.executable,str(SCRIPT),'-f',str(self.path),
            '-x','.2','-y','.3','-z','1000'],capture_output=True,text=True)
        self.assertEqual(bad.returncode,1)
        self.assertIn('less than 1000',bad.stderr)
        self.assertEqual(self.path.read_bytes(),filebytes,'Input HDF5 was changed')

    def test_nonfinite_positive_and_zero_weights(self):
        h=tool.weighted_pair(np.array([1,np.nan,np.inf]),
                              np.array([3,2,7]),.5)
        self.assertEqual(float(h[0]),2)
        self.assertTrue(np.isnan(h[1]) and np.isnan(h[2]))
        zero=tool.weighted_pair(np.array([1],np.float32),np.array([np.nan],np.float32),0)
        self.assertEqual(zero.dtype,np.float32)
        self.assertEqual(float(zero[0]),1)

    def test_point_nan_active_neighbor(self):
        # Use separate tiny copy to leave test source untouched.
        other=Path(self.tmp.name)/'with_nan.h5'
        make_h5(other)
        with h5py.File(other,'r+') as f:
            f['Current'][1,2,3]=np.nan
        with tool.CleanDataReader(other) as r:
            self.assertTrue(np.isnan(r.point(.25,.15,.035)['Current']))
            self.assertTrue(np.isfinite(r.point(.4,.5,.06)['Current']))
            exact=r.point(.2,.1,.03)
            self.assertTrue(np.isnan(exact['Current']))

    def test_noise_seed_point_cross_plane_and_independent_channels(self):
        with tool.CleanDataReader(self.path) as r:
            profiles=r.noise_profiles()
            pxy=r.plane('xy',.02)
            pyz=r.plane('yz',.2)
            pxz=r.plane('xz',.3)
            cur_xy,df_xy=tool.add_noise_to_plane(pxy,profiles,8101)
            cur_yz,df_yz=tool.add_noise_to_plane(pyz,profiles,8101)
            cur_xz,df_xz=tool.add_noise_to_plane(pxz,profiles,8101)
            # The common grid node x=.2 y=.3 z=.02 must have same additive noise.
            self.assertEqual(float(cur_xy[3,2]-pxy.current[3,2]),
                             float(cur_yz[2,3]-pyz.current[2,3]))
            self.assertEqual(float(cur_xy[3,2]-pxy.current[3,2]),
                             float(cur_xz[2,2]-pxz.current[2,2]))
            p=r.point(.2,.3,.02)
            noisy,sigma=tool.add_noise_to_point(p,.2,.3,.02,profiles,8101)
            self.assertAlmostEqual(noisy['Current'],float(cur_xy[3,2]),places=11)
            self.assertAlmostEqual(noisy['FrequencyShift'],float(df_xy[3,2]),places=11)
            self.assertEqual(sigma['Current'],.02)
            self.assertNotEqual(float(cur_xy[3,2]),float(df_xy[3,2]))
            cur2,_=tool.add_noise_to_plane(pxy,profiles,8102)
            self.assertFalse(np.array_equal(cur_xy,cur2))
            self.assertTrue(np.array_equal(tool.add_noise_to_plane(pxy,profiles,8101)[0],cur_xy))

    def test_gaussian_noise_statistics_large_native_grid(self):
        coords=np.arange(200,dtype=np.float64)*.1
        current=tool.gaussian_at_coordinates(coords[None,:],coords[:,None],1.,
                                              'Current',8101)
        df=tool.gaussian_at_coordinates(coords[None,:],coords[:,None],1.,
                                         'FrequencyShift',8101)
        self.assertEqual(current.shape,(200,200))
        self.assertLess(abs(float(current.mean())),.04)
        self.assertLess(abs(float(df.mean())),.04)
        self.assertLess(abs(float(current.std())-1),.04)
        self.assertLess(abs(float(df.std())-1),.04)
        self.assertLess(abs(float(np.corrcoef(current.ravel(),df.ravel())[0,1])),.04)

    def test_noise_smooth_and_endpoints(self):
        with tool.CleanDataReader(self.path) as r:
            profiles=r.noise_profiles()
        z,s=profiles['Current']
        np.testing.assert_allclose(tool.pchip_sigma(z,z,s),s,atol=1e-15)
        self.assertEqual(float(tool.pchip_sigma(-10,z,s)),float(s[0]))
        self.assertEqual(float(tool.pchip_sigma(10,z,s)),float(s[-1]))
        self.assertGreater(float(tool.pchip_sigma(.025,z,s)),.02)

    def test_color_modes_log_zero_and_hsv_endpoints(self):
        setting=tool.VisualSettings(current_scale='logabs')
        dat=np.array([[0.0,1e-5],[np.nan,1e-3]])
        shown,zero=tool.transform_current(dat,'logabs')
        self.assertTrue(zero[0,0])
        self.assertTrue(np.isnan(shown[0,0]))
        self.assertAlmostEqual(shown[0,1],-5)
        im,cmap,norm,label=tool.panel_color_data(dat,'Current',setting)
        self.assertLess(float(im[0,0]),float(norm.vmin))
        self.assertEqual(label,'log10(|I| / 1 nA)')
        rgb=tool.combined_hsv(np.array([[1,1.]]),np.array([[-1.,1.]]))
        self.assertGreater(rgb[0,0,2],rgb[0,0,0])  # low Δf blue
        self.assertGreater(rgb[0,1,0],rgb[0,1,2])  # high Δf red
        self.assertFalse(np.array_equal(rgb[0,0],rgb[0,1]))
        grey=tool.combined_hsv(np.array([[np.nan]]),np.array([[1.]]))
        np.testing.assert_equal(grey[0,0],[.5,.5,.5])

    def test_color_range_modes_and_pixel_boundaries(self):
        a=np.array([0,1,2,3,400],dtype=float)
        self.assertEqual(tool.finite_limits(a,'auto'),(0,400))
        a1,a2=tool.finite_limits(a,'percentile')
        self.assertTrue(0<a1<a2<400)
        self.assertEqual(tool.finite_limits(a,'manual',-5,5),(-5,5))
        with self.assertRaises(tool.DataToolError):
            tool.finite_limits(a,'manual',5,-5)
        self.assertAlmostEqual(tool._pixel_extent(self.x)[0],-.05)
        self.assertAlmostEqual(tool._pixel_extent(self.x)[1],.45)

    def test_manual_and_percentile_color_outliers_saturate(self):
        settings=tool.VisualSettings(current_range='manual',
              current_vmin=1., current_vmax=2., df_range='manual',
              df_vmin=-2.,df_vmax=2.)
        ic=np.array([[0.,1.5,8.]])
        plotted,cm,norm,label=tool.panel_color_data(ic,'Current',settings)
        np.testing.assert_array_equal(np.asarray(plotted),[[1.,1.5,2.]])
        df=np.array([[-9.,1.,20.]])
        plotted,cm,norm,label=tool.panel_color_data(df,'FrequencyShift',settings)
        np.testing.assert_array_equal(np.asarray(plotted),[[-2.,1.,2.]])
        settings.current_scale='logabs'
        settings.current_vmin=-4.
        settings.current_vmax=-2.
        plotted,cm,norm,label=tool.panel_color_data(
             np.array([[0,1e-6,1e-3,1.]]),'Current',settings)
        self.assertLess(float(plotted[0,0]),-4.)   # Zero intentionally black
        np.testing.assert_allclose(np.asarray(plotted[0,1:]),[-4.,-3.,-2.])
        self.assertEqual(tuple(cm(norm(float(plotted[0,0])))[:3]),(0.,0.,0.))

    def test_png_three_files_and_no_overwrite(self):
        out=Path(self.tmp.name)/'pngs'
        with tool.CleanDataReader(self.path) as r:
            p=r.plane('xz',.125)
        settings=tool.VisualSettings()
        a=tool.export_three_pngs(p,p.current,p.df,settings,False,8101,out)
        self.assertEqual(len(a),3)
        self.assertTrue(all(p.exists() and p.stat().st_size>10000 for p in a))
        import struct
        png_shapes={struct.unpack('>II',q.read_bytes()[16:24]) for q in a}
        self.assertEqual(len(png_shapes),1,'Exported channel dimensions must match')
        b=tool.export_three_pngs(p,p.current,p.df,settings,False,8101,out)
        self.assertTrue(all(q.exists() and q not in a for q in b))
        import struct
        png=a[0].read_bytes()
        self.assertEqual(png[:8],b'\x89PNG\r\n\x1a\n')
        cursor=8
        ppi=None
        while cursor < len(png):
            length=struct.unpack('>I',png[cursor:cursor+4])[0]
            kind=png[cursor+4:cursor+8]
            if kind==b'pHYs':
                ppmx,ppmy,unit=struct.unpack('>IIB',png[cursor+8:cursor+17])
                if unit==1:
                    ppi=ppmx*.0254
                break
            cursor+=12+length
        self.assertIsNotNone(ppi)
        self.assertAlmostEqual(ppi,300,delta=.5)

    def test_export_3d_surface_and_2d_plot_slots(self):
        """Current/Delta f keep 2D layouts; Combined becomes actual 3D axes."""
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        for plane_name, coord in [('xy',.02),('xz',.2),('yz',.2)]:
            with tool.CleanDataReader(self.path) as r:
                plane=r.plane(plane_name,coord)
            figsize,main_rect,color_rect,combined_rect=tool.export_figure_layout(plane)
            for channel in ('Current','FrequencyShift','Combined'):
                fig=Figure(figsize=figsize,dpi=100)
                FigureCanvasAgg(fig)
                ax=fig.add_axes(main_rect,projection='3d' if channel=='Combined' else None)
                cbax=fig.add_axes(color_rect)
                content={'Current':plane.current,'FrequencyShift':plane.df,
                         'Combined':(plane.current,plane.df)}[channel]
                ax=tool.render_panel(fig,channel,content,plane,tool.VisualSettings(),False,8101,
                                     axes=ax,colorbar_axis=cbax,combined_caption=False)
                if channel=='Combined':
                    self.assertEqual(ax.name,'3d')
                    self.assertIn('Combined 3D Surface',ax.get_title())
                    self.assertEqual(ax.get_zlabel(),'')
                    self.assertIn('Height: Current (nA)',ax.get_title())
                else:
                    self.assertEqual(ax.name,'rectilinear')
                    self.assertEqual(tuple(ax.get_position(original=True).bounds),tuple(main_rect))
                fig.canvas.draw()
                fig.clear()

    def test_info_metadata_read_no_cube(self):
        # Intentionally forbid even a SINGLE Current/DF voxel read.
        original_get=h5py.Dataset.__getitem__
        def guarded_get(dataset,key):
            if dataset.name in ('/Current','/FrequencyShift'):
                raise AssertionError('Info/metadata unexpectedly read a data cube!')
            return original_get(dataset,key)
        with patch.object(h5py.Dataset,'__getitem__',guarded_get):
            with tool.CleanDataReader(self.path) as r:
                self.assertIn('shape=',r.data_info())
                self.assertIn('Synthetic orientation test',r.metadata())

    def test_windows_cp1252_cli_noise_printing(self):
        # Windows subprocess pipes can use a legacy code page (e.g. cp1252).
        # Point output contains Greek sigma/Delta, which must never crash CLI.
        env = dict(os.environ)
        env['PYTHONIOENCODING'] = 'cp1252:strict'
        cmd = [sys.executable, str(SCRIPT), '-f', str(self.path),
               '-x', '.15', '-y', '.25', '-z', '.015', '--noise']
        result = subprocess.run(cmd, env=env, capture_output=True, timeout=30)
        stdout = result.stdout.decode('cp1252')
        stderr = result.stderr.decode('cp1252')
        self.assertEqual(result.returncode, 0, stderr)
        self.assertIn('Noise-added Current:', stdout)
        self.assertIn('sigma_Current(Z):', stdout)
        self.assertIn('Noise-added Deltaf:', stdout)
        # The GUI and normal UTF-8 CLI still retain scientific symbols.
        native = subprocess.run(cmd, capture_output=True, env={**env, 'PYTHONIOENCODING': 'utf-8'}, timeout=30)
        self.assertEqual(native.returncode, 0, native.stderr.decode('utf-8'))
        self.assertIn('σ_Current(Z):', native.stdout.decode('utf-8'))

    def test_cli_i_I_no_full_cubes_and_queries(self):
        def run(*args):
            # Decode using the subprocess's configured stdout encoding, even
            # when PYTHONIOENCODING overrides the platform locale.
            pipe_encoding = (os.environ.get('PYTHONIOENCODING', '').split(':')[0]
                             or locale.getpreferredencoding(False))
            return subprocess.run([sys.executable,str(SCRIPT),'-f',str(self.path),*args],
                                  text=True,encoding=pipe_encoding,
                                  capture_output=True,timeout=30)
        i=run('-i'); self.assertEqual(i.returncode,0,i.stderr)
        self.assertIn('Stored global min/max',i.stdout)
        self.assertIn('NO full cube scan',i.stdout)
        meta=run('-I');self.assertEqual(meta.returncode,0,meta.stderr)
        self.assertIn('system: Synthetic orientation test',meta.stdout)
        point=run('-x','.15','-y','.25','-z','.015')
        self.assertEqual(point.returncode,0,point.stderr)
        self.assertIn('Clean Current:',point.stdout)
        noisy=run('-x','.15','-y','.25','-z','.015','--noise')
        self.assertEqual(noisy.returncode,0,noisy.stderr)
        self.assertIn('Noise-added Current:',noisy.stdout)
        bad=run('-x','100','-y','0','-z','0')
        self.assertNotEqual(bad.returncode,0)
        self.assertIn('outside',bad.stderr)
        bad2=run('-x','.2','-y','.3')
        self.assertNotEqual(bad2.returncode,0)



    def test_combined_four_hues_reverse_and_legend(self):
        from matplotlib.colors import rgb_to_hsv
        current=np.array([[1.,1.,1.]])
        df=np.array([[-10.,0.,10.]])
        self.assertEqual(len(tool.COMBINED_PALETTES),4)
        for name,entry in tool.COMBINED_PALETTES.items():
            a=tool.combined_hsv(current,df,name)
            b=tool.combined_hsv(current,df,name,True)
            self.assertEqual(a.shape,(1,3,3))
            np.testing.assert_allclose(a[0,0],b[0,2],atol=1e-12)
            np.testing.assert_allclose(a[0,2],b[0,0],atol=1e-12)
            hsv=rgb_to_hsv(a)
            self.assertAlmostEqual(float(hsv[0,0,0]),entry[1],delta=1e-12)
            self.assertAlmostEqual(float(hsv[0,2,0]),entry[2],delta=1e-12)
            legend=tool.combined_legend(name)
            self.assertEqual(legend.shape,(40,96,3))
            self.assertTrue(np.isfinite(legend).all())
            self.assertFalse(np.array_equal(legend[0],legend[-1]))

    def test_cached_plane_bilinear_point_before_noise(self):
        with tool.CleanDataReader(self.path) as reader:
            plane=reader.plane('xy',.015)
            x,y=.145,.225
            local=tool.bilinear_plane_value(plane.current,plane.horizontal,plane.vertical,x,y)
            direct=reader.point(x,y,.015)['Current']
            self.assertAlmostEqual(local,float(direct),delta=1e-6)
            profiles=reader.noise_profiles()
        clean={'Current':local,'FrequencyShift':tool.bilinear_plane_value(
                        plane.df,plane.horizontal,plane.vertical,x,y)}
        noisy,_=tool.add_noise_to_point(clean,x,y,.015,profiles,8101)
        repeated,_=tool.add_noise_to_point(clean,x,y,.015,profiles,8101)
        self.assertEqual(noisy,repeated)
        with self.assertRaises(tool.DataToolError):
            tool.bilinear_plane_value(plane.current,plane.horizontal,plane.vertical,-1,.1)

    def test_seven_view_layouts(self):
        self.assertEqual(len(tool.VIEWS),7)
        self.assertEqual({len(v) for v in tool.VIEWS.values()},{1,2,3})
        self.assertEqual(len([v for v in tool.VIEWS.values() if len(v)==1]),3)
        self.assertEqual(len([v for v in tool.VIEWS.values() if len(v)==2]),3)
        self.assertEqual(len([v for v in tool.VIEWS.values() if len(v)==3]),1)

    def test_export_visible_two_and_zoom_and_combined_palette(self):
        with tool.CleanDataReader(self.path) as reader:
            p=reader.plane('xy',.02)
        settings=tool.VisualSettings(combined_palette='green_magenta',combined_reverse=True)
        out=Path(self.tmp.name)/'visible_pngs'
        a=tool.export_pngs(p,p.current,p.df,settings,False,8101,out,
                            channels=('Current','Combined'),
                            zoom_bounds=(.1,.3,.1,.4))
        self.assertEqual(len(a),2)
        self.assertEqual(a[0].name,'Current_XY_Z0.02_NoNoise.png')
        from PIL import Image
        import json
        with Image.open(a[0]) as im:
            self.assertEqual(json.loads(im.info['Description'])['export_scope'],'Current Zoom')
        self.assertIn('3D_',a[1].name)
        self.assertIn('HCurrent',a[1].name)
        self.assertTrue(all(q.exists() and q.stat().st_size>10000 for q in a))
        b=tool.export_pngs(p,p.current,p.df,settings,False,8101,out,
                            channels=('Current','Combined'),
                            zoom_bounds=(.1,.3,.1,.4))
        self.assertTrue(all(v not in a for v in b))
        c=tool.export_pngs(p,p.current,p.df,settings,False,8101,out,
                            channels=('FrequencyShift',))
        self.assertEqual(len(c),1)

    def test_composite_png_export_all_panel_combinations(self):
        """The combined export saves one figure, keeping 2D/3D and zoom."""
        import struct
        with tool.CleanDataReader(self.path) as reader:
            plane=reader.plane('xy',.02)
        settings=tool.VisualSettings()
        out=Path(self.tmp.name)/'composite_exports'
        for i,chs in enumerate(tool.VIEWS.values()):
            dest=out/f'view_{i}.png'
            saved=tool.export_visible_composite_png(
                plane,plane.current,plane.df,settings,False,8101,dest,chs,
                surface_config=tool.SurfaceConfig('Current',35,-135),
                zoom_bounds=(.1,.3,.1,.4) if len(chs)==3 else None)
            self.assertEqual(saved,dest)
            content=dest.read_bytes()
            self.assertTrue(content.startswith(b'\x89PNG\r\n\x1a\n'))
            width,height=struct.unpack('>II',content[16:24])
            self.assertEqual((width,height),(3600,2100))
            self.assertGreater(len(content),10000)
            from PIL import Image
            import json
            with Image.open(dest) as im:
                info=json.loads(im.info['Description'])
                self.assertEqual(info['panel_order'],['3D' if ch=='Combined' else ch for ch in chs])
                self.assertEqual(info['dataset'],self.path.name)
                self.assertIsNone(info['random_seed'])
                self.assertEqual(info['noise_multiplier'],0.0)
                self.assertEqual(info['export_scope'],'Current Zoom' if len(chs)==3 else 'Full Image')
                if len(chs)==3:
                    np.testing.assert_allclose(info['panels']['Current']['x_limits'],[.1,.3])
                    np.testing.assert_allclose(info['panels']['3D']['x_limits'],[0,.4])
            with self.assertRaises(tool.DataToolError):
                tool.export_visible_composite_png(
                    plane,plane.current,plane.df,settings,False,8101,dest,chs)
        with self.assertRaises(tool.DataToolError):
            tool.export_visible_composite_png(plane,plane.current,plane.df,
                   settings,False,8101,out/'no.png',())

    def test_coordinate_ticks_adaptive_all_planes_and_3d(self):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        physical=np.linspace(0,19.9,200)
        z=np.linspace(0,30,301)
        for kind,v in [('xy',physical),('xz',z),('yz',z)]:
            height=len(v)
            matrix=np.outer(np.linspace(0,1,height),np.linspace(0,1,200))+1.
            plane=tool.PlaneData(kind,1.,physical,v,matrix,matrix,
                                  physical[None,:],v[:,None],1.)
            fig=Figure(figsize=(8,6),dpi=100)
            FigureCanvasAgg(fig)
            ax=fig.add_subplot(111)
            tool.render_panel(fig,'Current',matrix,plane,tool.VisualSettings(),False,2026,axes=ax)
            before=[t for t in ax.get_yticks() if 0<=t<=3]
            ax.set_ylim(0,2)
            after=[t for t in ax.get_yticks() if 0<=t<=2]
            self.assertTrue(len(after)>=3)
            self.assertTrue(max(np.diff(after)) <= .5+1e-9)
            if kind!='xy':
                self.assertEqual(ax.get_ylabel(),'')
                self.assertIn('Vertical: Relative Z (Å)',ax.get_title())
            fig.clear()
        plane=tool.PlaneData('xy',1.,physical,physical,
                             matrix[:200,:],matrix[:200,:],
                             physical[None,:],physical[:,None],1.)
        fig=Figure(figsize=(8,6),dpi=100)
        FigureCanvasAgg(fig)
        ax=fig.add_subplot(111,projection='3d')
        tool.render_surface_panel(fig,plane.current,plane.df,plane,
                                  tool.VisualSettings(),tool.SurfaceConfig(),axes=ax)
        xticks=[t for t in ax.get_xticks() if 0<=t<=19.9]
        yticks=[t for t in ax.get_yticks() if 0<=t<=19.9]
        self.assertEqual(xticks,yticks)
        self.assertLessEqual(len(xticks),6)
        self.assertIn(5,xticks)
        self.assertEqual(ax.xaxis.get_major_formatter()(5),'5')
        self.assertIn('Height: Current (nA)',ax.get_title())
        fig.canvas.draw()
        fig.clear()

    def test_combined_cli_palette_and_flags(self):
        with tempfile.TemporaryDirectory(prefix='afm-stm-export-') as folder:
            cmd=[sys.executable,str(SCRIPT),'-f',str(self.path),'-z','.015',
                 '--combined-palette','purple_yellow','--combined-reverse',
                 '--output-dir',folder]
            p=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',timeout=40)
            self.assertEqual(p.returncode,0,p.stderr)
            result=list(Path(folder).glob('*.png'))
            self.assertEqual(len(result),3)
            self.assertTrue(any(q.name.startswith('3D_') for q in result))




class TestNew3DAndMultiplier(unittest.TestCase):
    def test_scaled_noise_exact_and_seed_stable(self):
        x=np.array([0.,1.,2.])
        X,Y=np.meshgrid(x,x)
        clean=tool.PlaneData('xy',1.,x,x,
              np.ones((3,3))*0.2,np.ones((3,3))*(-1.),X,Y,1.)
        profiles={c:(np.array([0.,2.]),np.array([.01,.02])) for c in tool.CHANNELS}
        raw=tool.add_noise_to_plane(clean,profiles,2026)
        same=tool.scaled_noise_plane(clean,profiles,2026,1)
        for a,b in zip(raw,same):np.testing.assert_array_equal(a,b)
        zero=tool.scaled_noise_plane(clean,profiles,2026,0)
        np.testing.assert_array_equal(zero[0],clean.current)
        np.testing.assert_array_equal(zero[1],clean.df)
        double=tool.scaled_noise_plane(clean,profiles,2026,2)
        np.testing.assert_allclose(double[0]-clean.current,2*(raw[0]-clean.current))
        np.testing.assert_allclose(double[1]-clean.df,2*(raw[1]-clean.df))
        original,_=tool.add_noise_to_point({'Current':.2,'FrequencyShift':-1.},1,1,1,profiles,2026)
        twice,sigma=tool.scaled_noise_point({'Current':.2,'FrequencyShift':-1.},1,1,1,profiles,2026,2)
        self.assertAlmostEqual(twice['Current']-.2,2*(original['Current']-.2))
        self.assertAlmostEqual(sigma['Current'],.03)
        for invalid in (-1,3.01,np.nan,np.inf):
            with self.assertRaises(tool.DataToolError):tool.validate_noise_multiplier(invalid)

    def test_3d_height_color_mapping_log_and_camera(self):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        x=np.linspace(0,2,8);X,Y=np.meshgrid(x,x)
        ci=np.exp(X)+.05
        df=-.2-1.5*np.exp(-((X-1)**2+(Y-1)**2))
        plane=tool.PlaneData('xy',1.,x,x,ci,df,X,Y,1.)
        for height in tool.CHANNELS:
            fig=Figure(figsize=(7,6));FigureCanvasAgg(fig)
            ax=fig.add_subplot(111,projection='3d')
            settings=tool.VisualSettings(current_scale='logabs')
            config=tool.SurfaceConfig(height,20,-45,8)
            tool.render_surface_panel(fig,ci,df,plane,settings,config,axes=ax)
            self.assertTrue(len(ax.collections)>0)
            self.assertAlmostEqual(ax.elev,20)
            self.assertAlmostEqual(ax.azim,-45)
            self.assertEqual(ax.get_zlabel(),'')
            self.assertIn('Height: ' + ('log10(|I| / 1 nA)' if height=='Current' else 'Δf (Hz)'),ax.get_title())
            fig.canvas.draw();fig.clear()
        for bad in (tool.SurfaceConfig('invalid'),tool.SurfaceConfig(elevation=400),
                    tool.SurfaceConfig(max_samples=101)):
            with self.assertRaises(tool.DataToolError):bad.validate()


class TestUpdatedViewport(unittest.TestCase):
    def test_clamping_preserves_size_and_never_exits_measured_range(self):
        self.assertEqual(tool.clamp_view_interval(-1,1,0,30),(0.,2.))
        self.assertEqual(tool.clamp_view_interval(29,31,0,30),(28.,30.))
        self.assertEqual(tool.clamp_view_interval(-10,50,0,30),(0.,30.))
        with self.assertRaises(tool.DataToolError):
            tool.clamp_view_interval(3,2,0,30)
        x=np.linspace(0,20,41);z=np.linspace(0,30,301)
        data=np.zeros((301,41))
        p=tool.PlaneData('xz',10.,x,z,data,data,x[None,:],z[:,None],10.)
        bounds=tool.clamp_view_box((5,15,-1,1),p)
        self.assertEqual(bounds,(5.,15.,0.,2.))
        self.assertEqual(tool.clamp_view_box((5,15,31,33),p),(5.,15.,28.,30.))

    def test_xz_yz_fill_2d_axes_with_auto_aspect(self):
        from matplotlib.figure import Figure
        x=np.linspace(0,20,41);z=np.linspace(0,30,301)
        data=np.tile(np.arange(len(z),dtype=float)[:,None],(1,len(x)))
        settings=tool.VisualSettings()
        self.assertEqual(settings.current_cmap,'magma')
        for plane in ('xz','yz'):
            p=tool.PlaneData(plane,1.,x,z,data,data,x[None,:],z[:,None],1.)
            fig=Figure(figsize=(5,4))
            ax=tool.render_panel(fig,'FrequencyShift',data,p,settings,False,2026)
            self.assertEqual(ax.get_aspect(),'auto')
            self.assertIn('Axes not equally scaled',ax.get_title())
            ax.set_xlim(5,15);ax.set_ylim(0,2)
            fig.canvas.draw()
            self.assertEqual(tuple(round(q,6) for q in ax.get_ylim()),(0,2))
            fig.clear()

class TestRelease10UIContracts(unittest.TestCase):
    def test_version_seed_default_and_cli_opt_in(self):
        self.assertEqual(tool.SOFTWARE_VERSION,'1.0')
        self.assertEqual(tool.DEFAULT_SEED,2026)
        clean_args=tool.create_parser().parse_args(['-z','1'])
        self.assertFalse(clean_args.noise)
        self.assertEqual(clean_args.seed,2026)
        self.assertTrue(tool.create_parser().parse_args(['--noise','-z','1']).noise)
        completed=subprocess.run([sys.executable,str(SCRIPT),'--version'],capture_output=True,
                                 text=True,check=True)
        self.assertEqual(completed.stdout.strip(),'TipVoxel 1.0')
        self.assertEqual(tool.APP_TITLE,'TipVoxel 1.0')

    def test_render_xy_labels_and_noise_titles(self):
        x=np.arange(4.,dtype=float)*.1
        y=x.copy()
        values=np.arange(16,dtype=float).reshape(4,4)
        for plane,expected_xlabel,expected_ylabel in (('xy','Å',''),('xz','X (Å)',''),
                                                       ('yz','Y (Å)','')):
            p=tool.PlaneData(plane,1.,x,y,values,values,x,y,1.)
            for noise,expected in ((True,'Noise: 1.00× | Seed: 2026'),(False,'No noise')):
                from matplotlib.figure import Figure
                fig=Figure(figsize=(4,4))
                ax=tool.render_panel(fig,'Current',values,p,tool.VisualSettings(),noise,2026)
                self.assertEqual(ax.get_xlabel(),expected_xlabel)
                self.assertEqual(ax.get_ylabel(),expected_ylabel)
                self.assertIn(expected,ax.get_title())
                if plane in ('xz','yz'):
                    self.assertIn('Vertical: Relative Z (Å)',ax.get_title())
                fig.clear()

    def test_combined_3d_title_and_camera(self):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        x=np.arange(5.,dtype=float)*.1
        plane=tool.PlaneData('xy',1.,x,x,np.ones((5,5)),np.ones((5,5)),x,x,1.)
        for compact in (False,True):
            fig=Figure(figsize=(8,6),dpi=90)
            FigureCanvasAgg(fig)
            ax=fig.add_axes([.12,.12,.65,.75],projection='3d')
            cfg=tool.SurfaceConfig('Current',60,45)
            ax=tool.render_panel(fig,'Combined',(plane.current,plane.df),plane,
                      tool.VisualSettings(),True,2026,axes=ax,
                      compact_colorbar=compact,surface_config=cfg)
            self.assertEqual(ax.name,'3d')
            self.assertIn('Combined 3D Surface',ax.get_title())
            self.assertIn('XY Z=1 Å',ax.get_title())
            self.assertEqual(ax.get_zlabel(),'')
            self.assertIn('Height: Current (nA)',ax.get_title())
            self.assertAlmostEqual(ax.elev,60)
            self.assertAlmostEqual(ax.azim,45)
            fig.canvas.draw()
            fig.clear()

    def test_compact_current_colorbar_log_title_and_xy_spatial_ticks(self):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        physical=np.arange(200,dtype=float)*.1
        arr=np.arange(200*200,dtype=float).reshape(200,200)+1.
        p=tool.PlaneData('xy',1.,physical,physical,arr,arr,
                         physical[None,:],physical[:,None],1.)
        for scale in ('linear','logabs'):
            fig=Figure(figsize=(8,6),dpi=90)
            FigureCanvasAgg(fig)
            ax=fig.add_axes([.08,.1,.38,.78])
            cbax=fig.add_axes([.48,.2,.025,.5])
            settings=tool.VisualSettings(current_scale=scale)
            tool.render_panel(fig,'Current',arr,p,settings,False,2026,
                              axes=ax,colorbar_axis=cbax,compact_colorbar=True)
            fig.canvas.draw()
            # Compact three-panel headings are left aligned with the bar,
            # rather than centered above it (including BOTH log-title lines).
            title=cbax.get_title(loc='left')
            self.assertEqual(cbax.get_title(loc='center'),'')
            if scale=='linear':self.assertEqual(title,'nA')
            else:
                self.assertIn('log₁₀',title)
                self.assertIn('/1 nA',title)
            heading=cbax._left_title
            self.assertEqual(heading.get_ha(),'left')
            self.assertAlmostEqual(heading.get_position()[0],0.)
            ticks_x=[float(x) for x in ax.get_xticks() if ax.get_xlim()[0]-.01<=x<=ax.get_xlim()[1]+.01]
            ticks_y=[float(y) for y in ax.get_yticks() if ax.get_ylim()[0]-.01<=y<=ax.get_ylim()[1]+.01]
            # Approximately five nice coordinate ticks, but never require a
            # specific terminal value beyond the measured 19.9 Å boundary.
            self.assertEqual(ticks_x,ticks_y)
            self.assertTrue(3 <= len(ticks_x) <= 6)
            self.assertIn(5.,ticks_x)
            self.assertIn(10.,ticks_x)
            self.assertEqual([ax.xaxis.get_major_formatter()(x) for x in ticks_x],
                             [f'{x:g}' for x in ticks_x])
            # Changing the visible limits must automatically re-locate ticks.
            ax.set_xlim(0,2);ax.set_ylim(0,2)
            changed=[t for t in ax.get_xticks() if -1e-10 <= t <= 2+1e-10]
            self.assertTrue(3 <= len(changed) <= 7)
            self.assertLess(max(np.diff(changed)),1.0)
            self.assertNotEqual(changed,ticks_x)
            fig.clear()

    def test_compact_frequency_shift_heading_left_and_sci_offset_untouched(self):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        coords=np.arange(200,dtype=float)*.1
        # Nearly constant data force a real Matplotlib scientific/offset label.
        vals=-.01+np.linspace(-1e-9,1e-9,200*200).reshape(200,200)
        p=tool.PlaneData('xy',30.,coords,coords,vals,vals,
                         coords[None,:],coords[:,None],30.)
        fig=Figure(figsize=(8,6),dpi=100)
        FigureCanvasAgg(fig)
        ax=fig.add_axes([.08,.10,.38,.78])
        cbax=fig.add_axes([.48,.20,.025,.5])
        tool.render_panel(fig,'FrequencyShift',vals,p,tool.VisualSettings(),False,2026,
                          axes=ax,colorbar_axis=cbax,compact_colorbar=True)
        fig.canvas.draw()
        self.assertEqual(cbax.get_title(loc='left'),'Hz')
        self.assertEqual(cbax.get_title(loc='center'),'')
        self.assertEqual(cbax._left_title.get_ha(),'left')
        self.assertTrue(cbax.yaxis.get_offset_text().get_text(),
                        'Matplotlib scientific offset must remain enabled')
        fig.clear()

    def test_noncompact_colorbar_still_uses_vertical_label(self):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        coords=np.arange(10,dtype=float)*.1
        vals=np.arange(100,dtype=float).reshape(10,10)+1.
        p=tool.PlaneData('xy',1.,coords,coords,vals,vals,
                         coords[None,:],coords[:,None],1.)
        fig=Figure(figsize=(8,6),dpi=100)
        FigureCanvasAgg(fig)
        ax=fig.add_axes([.08,.1,.38,.78])
        cbax=fig.add_axes([.50,.2,.025,.5])
        tool.render_panel(fig,'Current',vals,p,tool.VisualSettings(current_scale='logabs'),
                          False,2026,axes=ax,colorbar_axis=cbax,compact_colorbar=False)
        fig.canvas.draw()
        self.assertEqual(cbax.get_ylabel(),'log10(|I| / 1 nA)')
        self.assertEqual(cbax.get_title(loc='left'),'')
        fig.clear()

    def test_scientific_core_unchanged_since_release_1_0(self):
        """Regression guard: modified UI must not change clean/noise mathematics."""
        import ast,hashlib
        tree=ast.parse(SCRIPT.read_text(encoding='utf-8'))
        def funcs(tree):
            return {n.name:ast.dump(n,include_attributes=False) for n in tree.body
                    if isinstance(n,ast.FunctionDef)}
        after=funcs(tree)
        protected=('axis_bracket','weighted_pair','_open_validate',
             'pchip_sigma','gaussian_at_coordinates','add_noise_to_plane',
             'add_noise_to_point','combined_hsv','combined_legend',
             'bilinear_plane_value','finite_limits','transform_current',
             'panel_color_data')
        for name in protected:
            self.assertIn(name,after)
            digest=hashlib.sha256(after[name].encode('utf-8')).hexdigest()
            self.assertEqual(digest,RELEASE_1_0_CORE_HASHES[name],
                             f'Numerical function modified: {name}')

class TestConstantSignalDisplay(unittest.TestCase):
    def make_plane(self, current, df, orientation='xy'):
        x=np.linspace(2,8,current.shape[1]); y=np.linspace(1,11,current.shape[0])
        return tool.PlaneData(orientation,4.,x,y,current,df,x[None,:],y[:,None],15.)

    def render(self, channel, current, df, settings=None, config=None, orientation='xy'):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        p=self.make_plane(current,df,orientation)
        fig=Figure(figsize=(8,5)); FigureCanvasAgg(fig)
        ax=fig.add_axes([.1,.1,.65,.8],**({'projection':'3d'} if channel=='Combined' else {}))
        cb=fig.add_axes([.8,.2,.035,.6])
        tool.render_panel(fig,channel,(current,df) if channel=='Combined' else
                          current if channel=='Current' else df,p,settings or tool.VisualSettings(),
                          False,2026,axes=ax,colorbar_axis=cb,surface_config=config)
        fig.canvas.draw()
        return fig,ax,cb

    def test_constant_values_any_orientation_and_channel(self):
        for orientation in ('xy','xz','yz'):
            for channel,value in [('Current',0.),('Current',5.2),('FrequencyShift',-.01),
                                  ('FrequencyShift',7.25),('FrequencyShift',-8e-12)]:
                data=np.full((5,7),value,dtype=np.float32)
                with self.subTest(orientation=orientation,channel=channel,value=value):
                    fig,ax,cb=self.render(channel,data,data,orientation=orientation)
                    stored=float(data[0,0]); self.assertEqual(list(cb.get_yticks()),[stored])
                    self.assertEqual(cb.get_yticklabels()[0].get_text(),tool.format_display_number(stored))
                    self.assertFalse(cb.yaxis.get_offset_text().get_text())
                    self.assertEqual(ax._tipvoxel_color['color_limits'],[stored,stored])
                    # A one-color legend matches the actual image's mapped color.
                    np.testing.assert_allclose(cb.collections[-1].get_facecolors()[0],
                        ax.images[0].cmap(ax.images[0].norm(stored)))
                    fig.clear()

    def test_constant_surface_both_mappings(self):
        current=np.full((5,7),0.,dtype=np.float32)
        df=np.full((5,7),-.01,dtype=np.float32)
        for height in tool.CHANNELS:
            fig,ax,cb=self.render('Combined',current,df,config=tool.SurfaceConfig(height))
            expected=float(current[0,0] if height=='Current' else df[0,0])
            color=float(df[0,0] if height=='Current' else current[0,0])
            self.assertEqual(list(ax.get_zticks()),[expected])
            self.assertEqual(list(cb.get_yticks()),[color])
            self.assertFalse(ax.zaxis.get_offset_text().get_text())
            self.assertFalse(cb.yaxis.get_offset_text().get_text())
            self.assertEqual(ax._tipvoxel_surface['constant_height'],expected)
            fig.clear()

    def test_manual_limits_and_real_small_contrast(self):
        data=np.full((5,7),-.01,dtype=np.float32)
        settings=tool.VisualSettings(df_range='manual',df_vmin=-2,df_vmax=2)
        fig,ax,cb=self.render('FrequencyShift',data,data,settings)
        self.assertGreater(len(cb.get_yticks()),1)
        self.assertEqual(ax._tipvoxel_color['color_limits'],[-2,2]); fig.clear()
        data[2,3]=np.nextafter(data[2,3],np.float32(np.inf))
        self.assertIsNone(tool.constant_finite_value(data))
        for mode in ('auto','percentile'):
            fig,ax,cb=self.render('FrequencyShift',data,data,tool.VisualSettings(df_range=mode))
            self.assertIsNone(ax._tipvoxel_color['constant_value'])
            self.assertGreater(len(cb.get_yticks()),1)
            if mode=='auto':
                self.assertNotEqual(float(ax.images[0].norm(data.min())),float(ax.images[0].norm(data.max())))
            fig.clear()
        fig,ax,cb=self.render('Combined',data,data,config=tool.SurfaceConfig('FrequencyShift'))
        self.assertIsNone(ax._tipvoxel_surface['constant_height'])
        self.assertGreater(len(ax.get_zticks()),1); fig.clear()

    def test_log_and_missing_values(self):
        data=np.full((5,7),.01); data[0,0]=np.nan
        fig,ax,cb=self.render('Current',data,data,tool.VisualSettings(current_scale='logabs'))
        self.assertEqual(list(cb.get_yticks()),[-2.]); fig.clear()
        self.assertIsNone(tool.constant_finite_value([np.nan,np.inf]))
        zero=np.zeros((5,7))
        fig,ax,cb=self.render('Combined',zero,data,tool.VisualSettings(current_scale='logabs'))
        self.assertIsNone(ax._tipvoxel_surface['constant_height'])
        self.assertTrue(any('No finite values' in t.get_text() for t in ax.texts)); fig.clear()

    def test_presentation_does_not_change_raw_number(self):
        target=float(np.float32(-.01))
        self.assertEqual(tool.format_display_number(target),'-0.01')
        self.assertEqual(tool.format_display_number(0.),'0')
        self.assertNotEqual(tool.format_display_number(1e-20),'0')
        values={'Current':0.,'FrequencyShift':target}
        self.assertIn('-0.01 Hz',tool._point_message(1,2,3,values,display=True))
        self.assertIn(tool._format_number(target),tool._point_message(1,2,3,values))
        self.assertNotEqual(tool._format_number(target),tool.format_display_number(target))


class TestExportProvenance(unittest.TestCase):
    def test_all_names_and_precise_parameters(self):
        from dataclasses import replace
        x=np.arange(5)*.1
        a=np.ones((5,5))
        p=tool.PlaneData('xy',2.75,x,x,a,a,x,x,2.75)
        cfg=tool.SurfaceConfig('FrequencyShift',35,135)
        for channels in tool.VIEWS.values():
            label='_'.join('3D' if ch=='Combined' else ch for ch in channels)
            extra='_HFrequencyShift_El35_Az135' if 'Combined' in channels else ''
            self.assertEqual(tool.build_export_filename(p,channels,True,2026,1.,cfg),
                f'{label}_XY_Z2.75_N1.00_S2026{extra}.png')
        self.assertEqual(tool.build_export_filename(replace(p,plane='xz',coordinate=10.),('Current',),False,2026),'Current_XZ_Y10_NoNoise.png')
        self.assertEqual(tool.build_export_filename(replace(p,plane='yz',coordinate=12.5),('FrequencyShift',),True,2026,0.),'FrequencyShift_YZ_X12.5_N0.00_S2026.png')
        self.assertNotEqual(tool.build_export_filename(p,('Current',),True,1,1.00001),tool.build_export_filename(p,('Current',),True,1,1.00002))
        self.assertNotEqual(tool.build_export_filename(replace(p,coordinate=.1234567891),('Current',),True,1),tool.build_export_filename(replace(p,coordinate=.1234567892),('Current',),True,1))

    def test_titles_and_metadata_actual_rendered_ranges(self):
        import json
        from PIL import Image
        from matplotlib.figure import Figure
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'test.h5';make_h5(source)
            with tool.CleanDataReader(source) as reader:
                plane=reader.plane('xy',.1)
                profiles=tool.noise_profiles_at_z(reader.noise_profiles(),.1,float(reader.axes['z'][-1]))
            settings=tool.VisualSettings(current_range='manual',current_vmin=.1,current_vmax=3.,current_scale='logabs',df_reverse=True)
            config=tool.SurfaceConfig('FrequencyShift',60,45)
            seed=18446744073709551615
            for multiplier in (0.,.05,1.,2.5,3.,1.2345678):
                cur,df=tool.scaled_noise_plane(plane,profiles,seed,multiplier)
                fig=Figure()
                ax=tool.render_panel(fig,'Current',cur,plane,settings,True,seed,noise_multiplier=multiplier)
                self.assertIn(tool.format_noise_label(True,seed,multiplier),ax.get_title())
                self.assertIn('Synthetic Z extension',ax.get_title())
                fig.clear()
            cur,df=tool.scaled_noise_plane(plane,profiles,seed,2.5)
            dest=Path(directory)/tool.build_export_filename(plane,('Current','Combined'),True,seed,2.5,config)
            tool.export_visible_composite_png(plane,cur,df,settings,True,seed,dest,('Current','Combined'),surface_config=config,noise_multiplier=2.5)
            with Image.open(dest) as im:
                info=json.loads(im.info['Description'])
                self.assertEqual(im.info['Software'],'TipVoxel 1.0')
                self.assertEqual(info['random_seed'],seed)
                self.assertEqual(info['noise_multiplier'],2.5)
                self.assertTrue(info['synthetic_z_extension'])
                self.assertEqual(info['dataset'],'test.h5')
                self.assertEqual(info['panels']['Current']['color']['color_limits'],[.1,3.])
                self.assertEqual(info['panels']['Current']['color']['scale'],'logabs')
                self.assertEqual(info['panels']['3D']['surface']['height_channel'],'FrequencyShift')
                self.assertEqual(info['panels']['3D']['surface']['azimuth'],45.)
                self.assertEqual(info['panels']['3D']['color']['color_limits'],[.1,3.])


def gui_smoke_test():
    """Optional realistic GUI integration test; needs an available Tk display.

    Run on Windows: py TipVoxel_1_0_tests.py --gui-smoke
    Automatically tests UI transitions, synthetic point query, PNG export;
    doesn't touch the real HDF5 and closes itself.
    """
    import tkinter.filedialog as filedialog
    import tkinter.messagebox as messagebox
    import traceback
    with tempfile.TemporaryDirectory(prefix='afm-stm-gui-') as folder:
        file=Path(folder)/'fake.h5'
        make_h5(file)
        exported=Path(folder)/'exported'
        previous_ask=filedialog.askdirectory
        previous_info=messagebox.showinfo
        previous_error=messagebox.showerror
        filedialog.askdirectory=lambda **kwargs:str(exported)
        messagebox.showinfo=lambda *args,**kwargs:None
        failures=[]
        def report_error(*args,**kwargs):
            raise AssertionError('GUI popup error: '+str(args))
        messagebox.showerror=report_error

        def ready(app):
            if app.clean_plane is None:
                app.root.after(100,ready,app)
                return
            try:
                assert app.clean_plane.plane=='xy'
                assert len(app._selected_axes)==2
                app._select_palette(app.df_cmap_var,'RdBu_r')
                app.df_rev_var.set(True)
                app.current_scale_var.set('logabs')
                app.current_range_var.set('percentile')
                app.noise_var.set(True)
                app._render_cached()
                app.point_x.set('.2');app.point_y.set('.3');app.point_z.set('.02')
                app.query_point()
                assert 'Noise-added Current' in app.last_point_result
                app.export_gui()
                assert len(list(exported.glob('*.png')))==3
                app._set_visible_channels(('Combined',))
                app._render_cached()
                assert len(app._selected_axes)==0
                app.plane_var.set('yz')
                app._plane_changed()
                def check_yz():
                    if app.clean_plane is None or app.clean_plane.plane!='yz':
                        app.root.after(150,check_yz)
                        return
                    try:
                        app.reset_defaults()
                        def check_reset():
                            if app.clean_plane is None or app.clean_plane.plane!='xy':
                                app.root.after(150,check_reset)
                                return
                            try:
                                assert app.df_cmap_var.get()=='viridis'
                                assert app.noise_var.get() and app.seed_var.get()=='2026'
                                assert len(app._selected_axes)==2
                                from types import SimpleNamespace
                                app._on_image_click(SimpleNamespace(
                                    inaxes=app._selected_axes[0],xdata=.2,ydata=.3))
                                assert 'Selected Point: X=' in app.selected_coords_var.get(), repr(app.selected_coords_var.get())
                                assert 'Current=' in app.selected_values_var.get()
                                assert 'Δf=' in app.selected_values_var.get()
                                assert len(app._crosshairs)==2
                                app._clear_marker()
                                assert len(app._crosshairs)==0 and app._last_selected_xyz is None
                                assert app.go_query.instate(['disabled'])
                                app.popup_info('metadata')
                                app.root.after(200,app.close)
                            except Exception:
                                failures.append(traceback.format_exc())
                                app.close()
                        app.root.after(200,check_reset)
                    except Exception:
                        failures.append(traceback.format_exc())
                        app.close()
                app.root.after(200,check_yz)
            except Exception:
                failures.append(traceback.format_exc())
                app.close()
        try:
            tool.launch_gui(file,_test_hook=ready)
        finally:
            filedialog.askdirectory=previous_ask
            messagebox.showinfo=previous_info
            messagebox.showerror=previous_error
        if failures:
            raise AssertionError('\n'.join(failures))
    print('PASS: GUI integration smoke test (Tkinter, controls, point, PNG, reset).')



def gui_extended_smoke_test():
    """Interactive seven-view, shared-noise, zoom, stale state and export smoke.

    Run with --gui-extended-smoke on Windows; uses synthetic HDF5 only.
    """
    import tkinter.filedialog as filedialog
    import tkinter.messagebox as messagebox
    from types import SimpleNamespace
    import traceback
    with tempfile.TemporaryDirectory(prefix='afm-stm-gui-extended-') as folder:
        file=Path(folder)/'fake.h5'
        make_h5(file)
        exported=Path(folder)/'pngs'
        old_dir,old_info,old_error=filedialog.askdirectory,messagebox.showinfo,messagebox.showerror
        filedialog.askdirectory=lambda **k: str(exported)
        messagebox.showinfo=lambda *a,**k: None
        def popup_error(*a,**k):
            raise AssertionError('Unexpected GUI error popup: '+str(a))
        messagebox.showerror=popup_error
        errors=[]
        def ready(app):
            if app.clean_plane is None:
                app.root.after(100,ready,app);return
            try:
                self_axes=app._selected_axes
                assert len(self_axes)==2
                assert app._visible_channels()==('Current','FrequencyShift','Combined')
                assert app.noise_var.get() is True
                assert all(item[0]!='Subplots' for item in app.toolbar.toolitems)
                assert not app.toolbar.winfo_manager(), 'Redundant Matplotlib toolbar visible'
                assert app.toolbar.mode.name=='NONE'
                assert app.select_button['text']=='Select Point (ON)'
                app.rectangle_button.invoke()
                assert app.toolbar.mode.name=='ZOOM'
                assert '(ON)' in app.rectangle_button['text']
                app.pan_button.invoke()
                assert app.toolbar.mode.name=='PAN'
                app.pan_button.invoke()
                assert app.toolbar.mode.name=='NONE'
                app.select_button.invoke()
                assert app.toolbar.mode.name=='NONE'
                for label,channels in tool.VIEWS.items():
                    app._set_visible_channels(channels)
                    assert len(app._selected_axes)==sum(ch!='Combined' for ch in channels),label
                app._set_visible_channels(('Current','FrequencyShift'))
                assert all(k in app.channel_checks for k in ('Current','FrequencyShift','Combined'))
                a,b=app._selected_axes
                a.set_xlim(.1,.3)
                a.set_ylim(.1,.4)
                assert np.allclose(b.get_xlim(),(.1,.3))
                assert np.allclose(b.get_ylim(),(.1,.4))
                old_zoom=app._zoom_bounds
                app._select_palette(app.current_cmap_var,'copper')
                assert np.allclose(app._zoom_bounds,old_zoom)
                app.current_lock_var.set(True);app._toggle_lock('Current')
                locked=app._locked_limits['Current']
                assert locked is not None
                app.coord_var.set('.01')
                assert app._dirty and app.export_visible_button.instate(['disabled']), (app._dirty,repr(app.export_visible_button['state']),app.export_visible_button.state())
                app._select_palette(app.df_cmap_var,'plasma')
                assert app._dirty, 'Color edit incorrectly marked unapplied Z as applied'
                app.request_plane()
                def after_z():
                    if app.clean_plane.coordinate!=.01:
                        app.root.after(150,after_z);return
                    try:
                        assert app._locked_limits['Current']==locked
                        assert not app._dirty
                        assert np.allclose(app._zoom_bounds,old_zoom)
                        event=SimpleNamespace(inaxes=app._selected_axes[0],xdata=.2,ydata=.3)
                        app._on_image_click(event)
                        assert len(app._crosshairs)==2, (len(app._crosshairs),app.status_var.get(),app._interaction_mode(),app._last_selected_xyz)
                        assert app._last_selected_xyz is not None
                        assert app.go_query.instate(['!disabled'])
                        app._clear_marker()
                        assert len(app._crosshairs)==0 and app._last_selected_xyz is None
                        event.inaxes=app._selected_axes[0]  # rendered axes are re-created
                        app._on_image_click(event)
                        assert len(app._crosshairs)==2
                        app.noise_var.set(False);app._noise_changed()
                        app.open_selected_query()
                        assert app.mode_var.get()=='Point Query'
                        app.query_point()
                        assert 'Clean Current' in app.last_point_result
                        assert 'Clean interpolated values' in app.point_fresh_var.get()
                        app.point_x.set('.3')
                        assert app._point_dirty
                        assert 'Previous result' in app.point_fresh_var.get()
                        app.copy_result()
                        assert 'Query Point again' in app.status_var.get()
                        app._set_mode('Image Viewer')
                        app.current_lock_var.set(False);app._toggle_lock('Current')
                        app._set_visible_channels(('Current','Combined'))
                        app.combined_palette_var.set('cyan_orange')
                        app.combined_rev_var.set(True)
                        app._render_cached()
                        app.export_visible()
                        assert len(list(exported.glob('*.png')))==2
                        app.export_gui()
                        assert len(list(exported.glob('*.png')))==5
                        app.export_scope_var.set('Current Zoom')
                        app.export_visible()
                        assert len(list(exported.glob('*.png')))==7
                        app.reset_view()
                        assert app._zoom_bounds is None
                        app.reset_defaults()
                        def after_reset():
                            if app.clean_plane.plane!='xy':
                                app.root.after(130,after_reset);return
                            try:
                                assert app._visible_channels()==('Current','FrequencyShift','Combined')
                                assert app.current_cmap_var.get()=='magma'
                                assert app.combined_palette_var.get()=='blue_red'
                                assert len(app._selected_axes)==2
                                app.root.after(100,app.close)
                            except Exception:
                                errors.append(traceback.format_exc());app.close()
                        app.root.after(100,after_reset)
                    except Exception:
                        errors.append(traceback.format_exc());app.close()
                app.root.after(120,after_z)
            except Exception:
                errors.append(traceback.format_exc());app.close()
        try:
            tool.launch_gui(file,_test_hook=ready)
        finally:
            filedialog.askdirectory=old_dir
            messagebox.showinfo=old_info
            messagebox.showerror=old_error
        if errors:raise AssertionError('\n'.join(errors))
    print('PASS: Extended GUI smoke (seven views, zoom, color lock, stale state, point, selected/all/zoom export).')




def gui_release10_smoke_test():
    """Release 1.0 end-to-end actual Matplotlib-click and UX regression.

    Windows: py TipVoxel_1_0_tests.py --gui-release-smoke
    Uses only Matplotlib/Tkinter and a temporary synthetic HDF5 file.
    """
    from matplotlib.backend_bases import MouseEvent
    import traceback
    with tempfile.TemporaryDirectory(prefix='afm-stm-release10-') as folder:
        h5=Path(folder)/'release10.h5'
        make_h5(h5)
        failures=[]
        def ready(app):
            if app.clean_plane is None:
                app.root.after(120,ready,app);return
            try:
                assert app._visible_channels()==('Current','FrequencyShift','Combined')
                assert app.noise_var.get() and app.seed_var.get()=='2026'
                assert app._interaction_mode()=='NONE'
                assert app.select_button['text']=='Select Point (ON)'
                app.canvas.draw()
                x,y=app._selected_axes[0].transData.transform((.2,.3))
                mouse=MouseEvent('button_press_event',app.canvas,x=x,y=y,button=1)
                app.canvas.callbacks.process('button_press_event',mouse)
                assert len(app._crosshairs)==2, (app.status_var.get(),len(app._crosshairs))
                assert len(app._marker_outlines)==2
                assert all(art.get_color()=='#E62E37' for art in app._crosshairs)
                assert all(art.get_color()=='white' for art in app._marker_outlines)
                assert 'Selected Point: X=' in app.selected_coords_var.get()
                assert 'Current=' in app.selected_values_var.get()
                assert 'Δf=' in app.selected_values_var.get()
                assert 'WITH NOISE · seed 2026' in app.selected_values_var.get()
                assert app.go_query.instate(['!disabled'])
                # Hover output is independent from persistent selected point.
                from types import SimpleNamespace
                prior=app.selected_coords_var.get()
                app._on_mouse_motion(SimpleNamespace(inaxes=app._selected_axes[0],xdata=.11,ydata=.22))
                assert app.hover_var.get().startswith('Mouse Position: X=')
                assert app.selected_coords_var.get()==prior
                app._on_mouse_leave()
                assert app.hover_var.get().startswith('Mouse Position: move over')
                # New seed changes the selected noisy value, but not XYZ.
                prior_value=app.selected_values_var.get()
                app.seed_var.set('2027');app._apply_seed()
                assert app.selected_coords_var.get()==prior
                assert 'seed 2027' in app.selected_values_var.get()
                assert app.selected_values_var.get()!=prior_value
                # Toggling noise OFF selects clean values without altering XYZ.
                app.noise_var.set(False);app._noise_changed()
                assert 'WITHOUT NOISE' in app.selected_values_var.get()
                assert app.selected_coords_var.get()==prior
                app.noise_var.set(True);app.seed_var.set('2026');app._apply_seed()
                app.root.focus_force()
                app.root.event_generate('<Escape>')
                app.root.update_idletasks()
                assert not app._crosshairs and not app._marker_outlines
                assert app._last_selected_xyz is None
                assert app.selected_coords_var.get().startswith('Selected Point: none')
                assert app.selected_values_var.get()==''
                assert app.go_query.instate(['disabled'])
                assert app.last_point_result, 'Esc must preserve Point Query values'
                app.rectangle_button.invoke()
                assert app._interaction_mode()=='ZOOM'
                app.select_button.invoke()
                assert app._interaction_mode()=='NONE'
                app.pan_button.invoke()
                assert app._interaction_mode()=='PAN'
                app.select_button.invoke()
                assert app._interaction_mode()=='NONE'
                app.channel_checks['Combined'].invoke()
                assert app._visible_channels()==('Current','FrequencyShift')
                app.channel_checks['FrequencyShift'].invoke()
                assert app._visible_channels()==('Current',)
                app.channel_checks['Current'].invoke()
                assert app._visible_channels()==('Current',)
                app.channel_checks['FrequencyShift'].invoke()
                app.channel_checks['Combined'].invoke()
                assert all(ax.get_ylabel()=='' and ax.get_xlabel()=='Å' for ax in app._selected_axes)
                app.noise_var.set(False);app._noise_changed()
                assert 'WITHOUT NOISE' in app.display_var.get()
                app.noise_var.set(True);app._noise_changed()
                assert 'WITH NOISE' in app.display_var.get()
                app._set_mode('Point Query')
                assert 'seed 2026' in app.noise_status.get()
                app.reset_defaults()
                assert app.noise_var.get() and app.seed_var.get()=='2026'
                assert app._visible_channels()==('Current','FrequencyShift','Combined')
            except Exception:
                failures.append(traceback.format_exc())
            finally:
                app.root.after(150,app.close)
        tool.launch_gui(h5,_test_hook=ready)
        if failures:raise AssertionError('\n'.join(failures))
    print('PASS: GUI 1.0 regression — real click, Esc, select/zoom/pan, view checkboxes, noise, labels, defaults.')



class TestTipVoxelReleaseAssets(unittest.TestCase):
    """Protect TipVoxel 1.0 packaging/branding, separate from scientific math."""

    def test_version_name_and_relative_h5(self):
        self.assertEqual(tool.APP_TITLE, 'TipVoxel 1.0')
        self.assertEqual(tool.APP_VERSION, '1.0')
        self.assertEqual(tool.BRAND_HEADER_PNG, 'TipVoxel_1_0_brand_64.png')
        self.assertEqual(tool.BRAND_ABOUT_PNG, 'TipVoxel_1_0_brand_96.png')
        self.assertEqual(tool.resolve_file(None), ROOT / 'CoPc_Current_FrequencyShift_clean.h5')
        self.assertEqual(tool.DEFAULT_FILE, 'CoPc_Current_FrequencyShift_clean.h5')
        self.assertNotIn('C:\\Users\\', SCRIPT.read_text(encoding='utf-8'))

    def test_approved_svg_five_paths_unmodified(self):
        import xml.etree.ElementTree as ET
        svg=ROOT/'TipVoxel_1_0.svg'
        self.assertTrue(svg.is_file())
        root=ET.parse(svg).getroot()
        self.assertEqual(root.attrib['viewBox'], '0 0 100 100')
        paths=[p for p in root if p.tag.rsplit('}',1)[-1]=='path']
        self.assertEqual(len(paths),5)
        self.assertEqual([p.attrib['d'] for p in paths], [
            'M41 9H59L57 37L50 50L43 37Z',
            'M50 9H59L57 37L50 50Z',
            'M20 64L50 48L80 64L50 80Z',
            'M20 64L50 80V95L20 79Z',
            'M50 80L80 64V79L50 95Z',
        ])
        self.assertEqual([p.attrib['fill'] for p in paths], [
            '#8199A9','#4B7089','#54D4C6','#239DAA','#0C7188'])

    def test_rgba_icon_files_and_multisize_ico(self):
        import struct
        for sz in (16,24,32,48,64,128,256,1024):
            filename='TipVoxel_1_0.png' if sz==1024 else f'TipVoxel_1_0_{sz}.png'
            data=(ROOT/filename).read_bytes()
            self.assertTrue(data.startswith(b'\x89PNG\r\n\x1a\n'))
            w,h=struct.unpack('>II',data[16:24])
            self.assertEqual((w,h),(sz,sz))
            self.assertEqual(data[25],6, 'PNG needs RGBA transparency')
        for filename, size in ((tool.BRAND_HEADER_PNG, 64),
                               (tool.BRAND_ABOUT_PNG, 96)):
            raw_brand=(ROOT/filename).read_bytes()
            self.assertTrue(raw_brand.startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertEqual(struct.unpack('>II', raw_brand[16:24]),(size,size))
            self.assertEqual(raw_brand[25],6)
        raw=(ROOT/'TipVoxel_1_0.ico').read_bytes()
        self.assertEqual(struct.unpack('<HHH',raw[:6]),(0,1,7))
        available=[]
        for i in range(7):
            entry=struct.unpack('<BBBBHHII',raw[6+i*16:6+(i+1)*16])
            dim=256 if entry[0]==0 else entry[0]
            self.assertEqual(dim,256 if entry[1]==0 else entry[1])
            self.assertEqual(raw[entry[-1]:entry[-1]+8],b'\x89PNG\r\n\x1a\n')
            available.append(dim)
        self.assertEqual(available,[16,24,32,48,64,128,256])

    def test_launcher_is_relative_to_own_directory(self):
        launcher=(ROOT/'Launch_TipVoxel_1_0.pyw').read_text(encoding='utf-8')
        self.assertIn("Path(__file__).resolve().parent / 'TipVoxel_1_0.py'", launcher)
        self.assertIn("runpy.run_path(str(PROGRAM), run_name='__main__')", launcher)
        self.assertIn('show_failure',launcher)
        self.assertTrue((ROOT/'requirements.txt').is_file())

    def test_png_export_names_and_software_metadata(self):
        x=np.arange(5,dtype=float)*0.1
        cur=np.ones((5,5),dtype=float)
        df=np.arange(25,dtype=float).reshape(5,5)
        plane=tool.PlaneData('xy',1.0,x,x,cur,df,x,x,1.0)
        with tempfile.TemporaryDirectory() as folder:
            outputs=tool.export_pngs(plane,cur,df,tool.VisualSettings(),False,2026,Path(folder))
            self.assertEqual(len(outputs),3)
            self.assertEqual([p.name for p in outputs],['Current_XY_Z1_NoNoise.png','FrequencyShift_XY_Z1_NoNoise.png','3D_XY_Z1_NoNoise_HCurrent_El35_Az-135.png'])
            from PIL import Image
            for path in outputs:
                with Image.open(path) as im:
                    self.assertEqual(im.info['Software'],'TipVoxel 1.0')
            self.assertTrue(all(p.is_file() for p in outputs))


def gui_branding_smoke_test():
    """Display/test the logo and About, without requiring experimental HDF5."""
    import tkinter as tk
    import tempfile
    import traceback
    failures=[]
    with tempfile.TemporaryDirectory() as folder:
        h5=Path(folder)/'synthetic.h5'
        # Reuse the same scientifically valid tiny fixture as existing GUI tests.
        make_h5(h5)
        def ready(app):
            try:
                assert app.root.title() == 'TipVoxel 1.0'
                assert app._brand_icon is not None
                assert app._brand_icon.width() == 64
                assert app._brand_about_icon is not None
                assert app._brand_about_icon.width() == 96
                assert app._brand_icon is not app._taskbar_icon
                app.show_about()
                about=[w for w in app.root.winfo_children() if isinstance(w,tk.Toplevel)]
                assert len(about)==1, f'Unexpected extra window: {about}'
                assert about[0].title()=='About TipVoxel 1.0'
                def labels(widget):
                    found=[]
                    for child in widget.winfo_children():
                        if child.winfo_class() in ('TLabel','Label'):
                            found.append(str(child.cget('text')))
                        found.extend(labels(child))
                    return found
                about_text='\n'.join(labels(about[0]))
                assert 'Software development: Yunus E. Dogan' in about_text
                assert 'Eric I. Altman' not in about_text
                assert 'Clean Current and Frequency Shift data are read-only.' not in about_text
                assert app._last_selected_xyz is None
                about[0].destroy()
            except Exception:
                failures.append(traceback.format_exc())
            finally:
                app.root.after(150,app.close)
        tool.launch_gui(h5,_test_hook=ready)
    if failures:raise AssertionError('\n'.join(failures))
    print('PASS: TipVoxel 1.0 GUI title, bundled logo and on-demand About panel.')

def gui_z_extension_smoke_test():
    """GUI regression: real upper Z, slider cap, invalid entry, Point Query."""
    import tkinter.messagebox as messagebox
    import traceback
    failures=[]
    with tempfile.TemporaryDirectory(prefix='tipvoxel-z-smoke-') as folder:
        h5=Path(folder)/'synthetic.h5'
        make_h5(h5)
        # A realistic 0..30 Å range for verifying the exact slider sequence.
        with h5py.File(h5,'r+') as f:
            for key in ('z','Current','FrequencyShift'):
                del f[key]
            z=np.arange(31,dtype=float)
            current=np.broadcast_to((30-z)[None,None,:]*.001,(6,5,31)).copy().astype('f4')
            df=np.broadcast_to((-0.01-(30-z)*.02)[None,None,:],(6,5,31)).copy().astype('f4')
            f.create_dataset('z',data=z)
            f.create_dataset('Current',data=current)
            f.create_dataset('FrequencyShift',data=df)
            for ch in tool.CHANNELS:
                f[f'Noise/{ch}/zMeasured'][:]=[0,10,20,30]
        previous_error=messagebox.showerror
        shown_errors=[]
        messagebox.showerror=lambda *a,**k:shown_errors.append((a,k))
        def ready(app):
            if app.clean_plane is None:
                app.root.after(100,ready,app)
                return
            try:
                last=float(app.axes['z'][-1])
                self_original=app._xy_slider_upper
                assert self_original==last==30.
                assert 'Measured Z' in app.bounds_label.cget('text')
                for entered,upper in [(35,40),(42,50),(58,60),(67,70),
                                      (73,80),(82,90),(90,90),(105,90),(616,90)]:
                    app._sync_z_slider(entered)
                    assert app._xy_slider_upper==upper,(entered,app._xy_slider_upper,upper)
                assert 'outside slider' in app.extended_z_note.get()
                app.coord_var.set('35')
                app.request_plane()
                assert app._xy_slider_upper == 90
                def loaded():
                    if app.clean_plane is None or app.clean_plane.coordinate!=35.:
                        app.root.after(100,loaded)
                        return
                    try:
                        assert 'SYNTHETIC Z EXTENSION' in app.display_var.get(),app.display_var.get()
                        app.coord_var.set('616')
                        app.request_plane()
                        def loaded_far():
                            if app.clean_plane is None or app.clean_plane.coordinate!=616.:
                                app.root.after(100,loaded_far)
                                return
                            try:
                                assert 'outside slider' in app.extended_z_note.get()
                                assert app._xy_slider_upper <= float(app.axes['z'][0])+3*(last-float(app.axes['z'][0]))
                                app.point_x.set('.2');app.point_y.set('.3');app.point_z.set('616')
                                app.query_point()
                                assert 'Above measured Z' in app.last_point_result
                                app.coord_var.set('1000')
                                app.request_plane()
                                assert shown_errors and 'less than 1000' in str(shown_errors[-1])
                                assert app.clean_plane.coordinate==616.
                            except Exception:failures.append(traceback.format_exc())
                            app.close()
                        app.root.after(50,loaded_far)
                    except Exception:
                        failures.append(traceback.format_exc())
                        app.close()
                app.root.after(50,loaded)
            except Exception:
                failures.append(traceback.format_exc())
                app.close()
        try:tool.launch_gui(h5,_test_hook=ready)
        finally:messagebox.showerror=previous_error
        if failures:raise AssertionError('\n'.join(failures))
    print('PASS: Upper Z GUI smoke (slider cap, XY render, Point Query, invalid Z).')



def gui_xz_yz_outside_z_marker_smoke_test():
    """Regression: an XY selection at high synthetic Z must not stretch XZ/YZ.

    The point values must persist; the marker must return in XY and whenever
    selected Z is within the measured Z range. Uses synthetic HDF5 only.
    """
    from matplotlib.backend_bases import MouseEvent
    import traceback
    failures=[]
    with tempfile.TemporaryDirectory(prefix='tipvoxel-marker-z-') as folder:
        h5=Path(folder)/'synthetic.h5'
        make_h5(h5)
        # Realistic geometry: roughly 20 × 20 Å laterally, 0–30 Å vertically.
        with h5py.File(h5,'r+') as f:
            for key in ('x','y','z','Current','FrequencyShift'):
                del f[key]
            x=np.linspace(0,19.9,5); y=np.linspace(0,19.9,6)
            z=np.arange(31,dtype=float)
            current=np.broadcast_to((30-z)[None,None,:]*.001,(6,5,31)).copy().astype('f4')
            df=np.broadcast_to((-0.01-(30-z)*.02)[None,None,:],(6,5,31)).copy().astype('f4')
            for key,data in (('x',x),('y',y),('z',z),('Current',current),('FrequencyShift',df)):
                f.create_dataset(key,data=data)
            for ch in tool.CHANNELS:
                f[f'Noise/{ch}/zMeasured'][:]=[0,10,20,30]
        expected_zmax=30.0
        def ready(app):
            if app.clean_plane is None:
                app.root.after(100,ready,app);return
            try:
                assert app.clean_plane.plane=='xy'
                # Render a synthetic XY slice above the last measured z plane.
                app.coord_var.set('90');app.request_plane()
                def high_xy_ready():
                    if app.clean_plane.plane!='xy' or app.clean_plane.coordinate!=90:
                        app.root.after(80,high_xy_ready);return
                    try:
                        app.canvas.draw()
                        pixel=app._selected_axes[0].transData.transform((10,10))
                        event=MouseEvent('button_press_event',app.canvas,
                                         x=pixel[0],y=pixel[1],button=1)
                        app.canvas.callbacks.process('button_press_event',event)
                        assert app._last_selected_xyz is not None
                        assert abs(app._last_selected_xyz[2]-90)<1e-10
                        assert len(app._crosshairs)==2
                        point=app._last_selected_xyz
                        point_query=app.last_point_result
                        assert 'Current=' in app.selected_values_var.get()
                        app.plane_var.set('xz');app._plane_changed()
                        def xz_ready():
                            if app.clean_plane.plane!='xz':
                                app.root.after(80,xz_ready);return
                            try:
                                assert app._last_selected_xyz==point
                                assert app.last_point_result==point_query
                                assert len(app._crosshairs)==0 and len(app._marker_outlines)==0
                                assert 'Marker hidden' in app.status_var.get()
                                assert 'Selected Point' in app.selected_coords_var.get()
                                assert 'Current=' in app.selected_values_var.get()
                                for ax in app._selected_axes:
                                    assert ax.get_ylim()[1] < expected_zmax+2.0,ax.get_ylim()
                                # At a measured Z the marker behaves exactly as before.
                                app._last_selected_xyz=(point[0],point[1],15.0)
                                app._render_cached()
                                assert len(app._crosshairs)==2
                                assert all(ax.get_ylim()[1] < expected_zmax+2.0 for ax in app._selected_axes)
                                app._last_selected_xyz=point
                                app._render_cached()
                                assert len(app._crosshairs)==0
                                app.plane_var.set('yz');app._plane_changed()
                                def yz_ready():
                                    if app.clean_plane.plane!='yz':
                                        app.root.after(80,yz_ready);return
                                    try:
                                        assert app._last_selected_xyz==point
                                        assert len(app._crosshairs)==0
                                        assert 'Marker hidden' in app.status_var.get()
                                        assert all(ax.get_ylim()[1]<expected_zmax+2.0 for ax in app._selected_axes)
                                        app.plane_var.set('xy');app._plane_changed()
                                        def xy_ready():
                                            if app.clean_plane.plane!='xy':
                                                app.root.after(80,xy_ready);return
                                            try:
                                                assert app._last_selected_xyz==point
                                                assert len(app._crosshairs)==2
                                                assert app.last_point_result==point_query
                                                assert 'Marker hidden' not in app.status_var.get()
                                            except Exception:failures.append(traceback.format_exc())
                                            finally:app.close()
                                        app.root.after(80,xy_ready)
                                    except Exception:
                                        failures.append(traceback.format_exc());app.close()
                                app.root.after(80,yz_ready)
                            except Exception:
                                failures.append(traceback.format_exc());app.close()
                        app.root.after(80,xz_ready)
                    except Exception:
                        failures.append(traceback.format_exc());app.close()
                app.root.after(80,high_xy_ready)
            except Exception:
                failures.append(traceback.format_exc());app.close()
        tool.launch_gui(h5,_test_hook=ready)
    if failures:raise AssertionError('\n'.join(failures))
    print('PASS: High-Z XY selection hidden in measured XZ/YZ without resizing axes; marker restored in XY.')


def gui_3d_noise_smoke_test():
    """Real Tk/Matplotlib smoke: camera Render, multiplier, and exports."""
    import tkinter.filedialog as filedialog
    import tkinter.messagebox as messagebox
    import traceback
    from types import SimpleNamespace
    with tempfile.TemporaryDirectory(prefix='tipvoxel-3d-noise-') as folder:
        path=Path(folder)/'data.h5'
        make_h5(path)
        exported=Path(folder)/'exported'
        old_dir,old_save,old_info,old_error=(filedialog.askdirectory,
            filedialog.asksaveasfilename,messagebox.showinfo,messagebox.showerror)
        filedialog.askdirectory=lambda **kwargs:str(exported)
        filedialog.asksaveasfilename=lambda **kwargs:str(exported/'composite.png')
        messagebox.showinfo=lambda *args,**kwargs:None
        def popup_error(*args,**kwargs):
            raise AssertionError('Unexpected GUI popup: '+str(args))
        messagebox.showerror=popup_error
        failures=[]
        def ready(app):
            if app.clean_plane is None:
                app.root.after(100,ready,app);return
            try:
                assert app._visible_channels()==('Current','FrequencyShift','Combined')
                axes3d=[a for a in app.figure.axes if a.name=='3d']
                assert len(axes3d)==1
                assert axes3d[0].get_zlabel()==''
                assert 'Height: Current (nA)' in axes3d[0].get_title()
                assert app._surface_snapshot is not None
                assert app._surface_snapshot[4].height_channel=='Current'
                baseline=app._shown_current.copy()
                clean=app.clean_plane.current.copy()
                app.surface_height_var.set('Current')
                app._set_surface_corner(45)  # auto redraw of 3D
                app.surface_elev_var.set('60')
                app._mark_surface_pending()
                axes3d=[a for a in app.figure.axes if a.name=='3d']
                assert axes3d[0].get_zlabel()==''
                assert 'Height: Current (nA)' in axes3d[0].get_title()
                assert axes3d[0].elev==60 and axes3d[0].azim==45
                assert not app._surface_pending
                old3d=app._surface_snapshot[1].copy()
                app.noise_multiplier_var.set(2.0)
                app._noise_multiplier_released()
                np.testing.assert_allclose(app._shown_current-clean,2*(baseline-clean),atol=1e-12)
                assert not app._surface_pending
                assert not np.array_equal(app._surface_snapshot[1],old3d)
                assert '2.00×' in app.noise_status.get()
                np.testing.assert_allclose(app._surface_snapshot[1],app._shown_current)
                app.point_x.set('.2');app.point_y.set('.3');app.point_z.set('.02')
                app.query_point()
                with tool.CleanDataReader(path) as r:
                    cleanpoint=r.point(.2,.3,.02)
                    profiles=r.noise_profiles()
                expected,_=tool.scaled_noise_point(cleanpoint,.2,.3,.02,profiles,2026,2.0)
                assert app.point_current_value.get()==tool.format_display_number(expected['Current'])
                assert app._last_query[4]['Current']==expected['Current']
                app._set_visible_channels(('Combined',))
                assert not app._selected_axes
                app.noise_multiplier_var.set(2.75)  # un-applied draft slider
                app.export_visible()
                pngs=list(exported.glob('*.png'))
                assert len(pngs)==1 and pngs[0].name.startswith('3D_')
                assert pngs[0].stat().st_size>10000
                import json
                from PIL import Image
                assert '_N2.00_S2026_' in pngs[0].name
                with Image.open(pngs[0]) as im:
                    assert json.loads(im.info['Description'])['noise_multiplier']==2.0
                app.noise_multiplier_var.set(2.0)
                app._set_visible_channels(('Current','FrequencyShift','Combined'))
                app.export_gui()
                assert len(list(exported.glob('*.png')))==4
                assert app.export_one_button.instate(['!disabled'])
                app.export_one_png()
                composite=exported/'composite.png'
                assert composite.is_file() and composite.stat().st_size>20000
                assert len(list(exported.glob('*.png')))==5
                app._reset_surface_settings()
                assert not app._surface_pending
                assert app._surface_snapshot[4].azimuth==-135
                assert app._surface_snapshot[4].height_channel=='Current'
                app.root.after(100,app.close)
            except Exception:
                failures.append(traceback.format_exc())
                app.close()
        try:
            tool.launch_gui(path,_test_hook=ready)
        finally:
            filedialog.askdirectory=old_dir
            filedialog.asksaveasfilename=old_save
            messagebox.showinfo=old_info
            messagebox.showerror=old_error
        if failures:
            raise AssertionError('\n'.join(failures))
        print('PASS: 3D Combined GUI, auto camera refresh, shared noise factor, point query, PNG export.')




def gui_viewport_smoke_test():
    """Real Tk/Matplotlib: XZ rectangle, manual limits, bounded pan/zoom."""
    from matplotlib.backend_bases import MouseEvent
    import tkinter as tk
    from tkinter import ttk
    import tkinter.messagebox as messagebox
    import traceback
    failures=[]
    with tempfile.TemporaryDirectory(prefix='tipvoxel-viewport-') as folder:
        path=Path(folder)/'physical20x30.h5'
        make_h5(path)
        # Moderate but realistic 20x20 Å by 0..30 Å volume.
        with h5py.File(path,'r+') as f:
            for key in ('x','y','z','Current','FrequencyShift'):
                del f[key]
            x=np.arange(0,20.01,.5)
            y=np.arange(0,20.01,.5)
            z=np.arange(31,dtype=float)
            yy,xx,zz=np.meshgrid(y,x,z,indexing='ij')
            c=(.003+.002*xx+.0001*zz).astype('f4')
            df=(-3.0+ .01*xx +.02*zz +.1*np.cos(yy)).astype('f4')
            for key,arr in [('x',x),('y',y),('z',z),('Current',c),('FrequencyShift',df)]:
                f.create_dataset(key,data=arr)
            for channel in tool.CHANNELS:
                f[f'Noise/{channel}/zMeasured'][:]=[0,10,20,30]
        old_error=messagebox.showerror
        errors=[]
        messagebox.showerror=lambda *a,**k:errors.append((a,k))
        def ready(app):
            if app.clean_plane is None:
                app.root.after(100,ready,app);return
            try:
                assert app.coord_var.get()=='0',app.coord_var.get()
                assert app.current_cmap_var.get()=='magma'
                assert app._surface_snapshot[4].height_channel=='Current'
                app.plane_var.set('xz');app._plane_changed()
                def check_xz():
                    if app.clean_plane.plane!='xz':
                        app.root.after(100,check_xz);return
                    try:
                        ax=app._selected_axes[0]
                        assert ax.get_aspect()=='auto',ax.get_aspect()
                        # Rectangle zoom, using REAL toolbar and MouseEvent callbacks.
                        app.canvas.draw()
                        app.rectangle_button.invoke()
                        assert app._interaction_mode()=='ZOOM'
                        x0,y0=ax.transData.transform((5,0.2))
                        x1,y1=ax.transData.transform((15,2))
                        for eventname,px,py in [('button_press_event',x0,y0),
                                                ('button_release_event',x1,y1)]:
                            event=MouseEvent(eventname,app.canvas,px,py,button=1)
                            app.canvas.callbacks.process(eventname,event)
                        app._select_point()
                        xlo,xhi=ax.get_xlim();zlo,zhi=ax.get_ylim()
                        assert 4.8<=xlo<=5.2,(xlo,xhi,zlo,zhi)
                        assert 14.8<=xhi<=15.2,(xlo,xhi,zlo,zhi)
                        assert 0<=zlo<.5,(xlo,xhi,zlo,zhi)
                        assert 1.7<zhi<=2.2,(xlo,xhi,zlo,zhi)
                        app.canvas.draw()
                        # Auto aspect fills available 2D axis height.
                        box=ax.get_window_extent()
                        assert box.height>100,(box.width,box.height)
                        # Native Pan mode must not enter negative coordinates.
                        app.pan_button.invoke()
                        assert app._interaction_mode()=='PAN'
                        ax.set_xlim(-4,6)
                        assert ax.get_xlim()[0]>=-1e-9,ax.get_xlim()
                        ax.set_ylim(-1,1)
                        assert ax.get_ylim()[0]>=-1e-9,ax.get_ylim()
                        ax.set_ylim(29,31)
                        assert ax.get_ylim()[1]<=30+1e-9,ax.get_ylim()
                        ax.set_xlim(16,26)
                        assert ax.get_xlim()[1]<=20+1e-9,ax.get_xlim()
                        app._select_point()
                        # Manual coordinates: single shared viewport mechanism.
                        app._manual_view_dialog()
                        pop=[w for w in app.root.winfo_children() if isinstance(w,tk.Toplevel) and
                             w.title().startswith('Set View Limits')][-1]
                        def collect(parent,cls):
                            answer=[]
                            for child in parent.winfo_children():
                                if isinstance(child,cls):answer.append(child)
                                answer+=collect(child,cls)
                            return answer
                        entries=collect(pop,ttk.Entry)
                        assert len(entries)==4,len(entries)
                        for e,val in zip(entries,('5','15','0','2')):
                            e.delete(0,'end');e.insert(0,val)
                        buttons=collect(pop,ttk.Button)
                        next(b for b in buttons if b.cget('text')=='Apply View').invoke()
                        assert np.allclose(app._selected_axes[0].get_xlim(),(5,15)),app._selected_axes[0].get_xlim()
                        assert np.allclose(app._selected_axes[0].get_ylim(),(0,2)),app._selected_axes[0].get_ylim()
                        assert not errors,errors
                        assert app._zoom_bounds is not None
                        assert app._surface_snapshot[4].height_channel=='Current'
                    except Exception:failures.append(traceback.format_exc())
                    finally:app.close()
                app.root.after(100,check_xz)
            except Exception:
                failures.append(traceback.format_exc());app.close()
        try:tool.launch_gui(path,_test_hook=ready)
        finally:messagebox.showerror=old_error
    if failures:raise AssertionError('\n'.join(failures))
    print('PASS: 3D startup defaults; XZ real Rectangle Zoom, auto aspect, bounded Pan, manual viewport.')


if __name__=='__main__':
    if '--gui-viewport-smoke' in sys.argv:
        gui_viewport_smoke_test()
    elif '--gui-3d-noise-smoke' in sys.argv:
        gui_3d_noise_smoke_test()
    elif '--gui-marker-z-smoke' in sys.argv:
        gui_xz_yz_outside_z_marker_smoke_test()
    elif '--gui-z-smoke' in sys.argv:
        gui_z_extension_smoke_test()
    elif '--gui-branding-smoke' in sys.argv:
        gui_branding_smoke_test()
    elif '--gui-release-smoke' in sys.argv:
        gui_release10_smoke_test()
    elif '--gui-extended-smoke' in sys.argv:
        gui_extended_smoke_test()
    elif '--gui-smoke' in sys.argv:
        gui_smoke_test()
    else:
        unittest.main(verbosity=2)

