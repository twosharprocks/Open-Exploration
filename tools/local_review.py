"""Experimental local metric cave review. Run inside QGIS Python on trusted inputs."""
import argparse
import json
import math
import os
from pathlib import Path
import sqlite3

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import (
    Qgis, QgsApplication, QgsLineSymbol, QgsMapRendererParallelJob, QgsMapSettings,
    QgsMarkerSymbol, QgsPalLayerSettings, QgsProject, QgsRasterLayer, QgsRectangle,
    QgsReferencedRectangle, QgsSingleSymbolRenderer, QgsTextBufferSettings,
    QgsLayerTreeModel, QgsMapThemeCollection,
    QgsTextFormat, QgsVectorLayer, QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor, QFont

PALETTE = {'Raven': (20, 109, 147), 'Drone': (122, 79, 162), 'X5': (213, 89, 22)}
TITLES = dict(scene='Colour plan and valley', plan='Print plan', cuts='Section locations',
              routes='X5 camera paths · approximate',
              pins='Landmarks', **{k: k+' point coverage' for k in PALETTE})
THEMES = {'01   Colour plan': ('pins','cuts','scene'),
          '02   Print plan': ('pins','cuts','plan'),
          '03   Point coverage': ('pins','cuts','X5','Drone','Raven'),
          '04   Camera paths and coverage': ('pins','routes','X5','Drone','Raven')}


def vectors(doc, ref, dest):
    ds = ogr.GetDriverByName('GPKG').CreateDataSource(str(dest))
    for key in ('pins', 'cuts', 'routes'):
        point = key == 'pins'
        kind = ogr.wkbPoint if point else ogr.wkbLineString
        if key == 'routes':
            kind = ogr.wkbLineString25D
        layer = ds.CreateLayer(key, ref, kind)
        fields = (['name', 'note', 'east_m', 'north_m', 'latitude', 'longitude'] if point
                  else ['name', 'section', 'samples', 'sample_width_m', 'sample_height_m'])
        if key == 'routes':
            fields = ['name','note','start_s','end_s']
        for name in fields:
            typ = (ogr.OFTString if name in ('name', 'note', 'section') else
                   ogr.OFTInteger if name == 'samples' else ogr.OFTReal)
            layer.CreateField(ogr.FieldDefn(name, typ))
        for spec in doc[key]:
            geom = ogr.Geometry(kind)
            for xyz in ([spec['xy']] if point else spec['line']):
                if len(xyz)==3:
                    geom.AddPoint(*xyz)
                else:
                    geom.AddPoint_2D(*xyz)
            values = ([spec['name'], spec['note'], *spec['xy'], spec.get('lat'), spec.get('lon')]
                      if point else [spec['name'], 'Camera trajectory only. Passage boundaries unknown.',
                                     spec['start'],spec['end']] if key=='routes'
                      else [spec['name'], spec['id'], spec['n'], *spec['span']])
            item = ogr.Feature(layer.GetLayerDefn())
            for name, value in zip(fields, values, strict=True):
                if value is not None:
                    item.SetField(name, value)
            item.SetGeometry(geom)
            layer.CreateFeature(item)
    ds.FlushCache()


def raster(data, extent, ref, out):
    left, bottom, right, top = extent
    bands, h, w = data.shape
    pixel = (right-left)/w
    if not math.isclose(pixel, (top-bottom)/h):
        raise ValueError('Expected square grid cells')
    ds = gdal.GetDriverByName('GTiff').Create(str(out), w, h, bands, gdal.GDT_Byte,
                                             options=['COMPRESS=DEFLATE', 'TILED=YES'])
    ds.SetGeoTransform((left, pixel, 0, top, 0, -pixel))
    ds.SetSpatialRef(ref)
    for n, values in enumerate(data):
        band = ds.GetRasterBand(n+1)
        band.SetColorInterpretation(gdal.GCI_GrayIndex if bands == 1 else gdal.GCI_RedBand+n)
        band.WriteArray(values)
    ds.FlushCache()


def labels(layer, point):
    cfg = QgsPalLayerSettings()
    cfg.isExpression = True
    cfg.fieldName = '"name"' if point else '"section"'
    cfg.placement = (Qgis.LabelPlacement.OrderedPositionsAroundPoint if point
                     else Qgis.LabelPlacement.Line)
    cfg.dist = 3 if point else 1.2
    fmt = QgsTextFormat()
    fmt.setFont(QFont('Arial', 10, QFont.Bold))
    fmt.setSize(10 if point else 9)
    fmt.setColor(QColor('#132b39' if point else '#763611'))
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(1.0)
    buf.setColor(QColor('#ffffff'))
    fmt.setBuffer(buf)
    cfg.setFormat(fmt)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(cfg))
    layer.setLabelsEnabled(True)
    layer.setDisplayExpression('"name"')


def create(doc, stage, out):
    out.mkdir()
    ref = osr.SpatialReference()
    ref.SetLocalCS('CaveFlow local survey')
    ref.SetLinearUnits('metre', 1.0)
    vectors(doc, ref, out/'review.gpkg')
    project = QgsProject.instance()
    project.clear()
    project.setFileName(str(out/'Review.qgz'))
    project.setFilePathStorage(Qgis.FilePathType.Relative)
    project.setTitle(doc['title']+'  /  Local metres  /  Approximate north')
    project.setBackgroundColor(QColor('#f1f5f6'))
    for key in ('scene', 'plan', *PALETTE, 'routes','cuts', 'pins'):
        if key in ('cuts','pins','routes'):
            layer = QgsVectorLayer(str(out/'review.gpkg')+'|layername='+key, TITLES[key], 'ogr')
            layer.setReadOnly(True)
            point = key == 'pins'
            symbol = (QgsMarkerSymbol.createSimple(dict(name='circle', size='3.7',
                      color='#ffcd51', outline_color='#102f40', outline_width='0.62'))
                      if point else QgsLineSymbol.createSimple(dict(line_color='#ff882f',
                      line_width='.75', line_style='dash')))
            if key == 'routes':
                symbol = QgsLineSymbol.createSimple(dict(line_color='#c70b63',line_width='.68',line_style='dash'))
                layer.setDisplayExpression('"name"')
            else:
                labels(layer, point)
            layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        else:
            if key in PALETTE:
                counts = np.load(stage/(key+'.npy'), allow_pickle=False)
                if int(counts.sum()) != doc['sources'][key]['in_plan']:
                    raise ValueError('Point grid count mismatch')
                data = np.empty((4,*counts.shape), np.uint8)
                data[:3] = np.array(PALETTE[key])[:,None,None]
                data[3] = (counts>0)*255
            else:
                data = gdal.Open(doc['images'][key]).ReadAsArray()
                if data.dtype != np.uint8:
                    raise ValueError('Expected byte artwork')
                if data.ndim == 2:
                    data = data[None,:,:]
            dest = out/(key+'.tif')
            raster(data, doc['bounds'], ref, dest)
            layer = QgsRasterLayer(str(dest), TITLES[key])
        if not layer.isValid():
            raise ValueError(key)
        project.addMapLayer(layer)
        if key == 'pins':
            project.setCrs(layer.crs())
        project.layerTreeRoot().findLayer(layer.id()).setItemVisibilityChecked(
            key in ('pins','cuts','scene'))
    root = project.layerTreeRoot()
    model = QgsLayerTreeModel(root)
    for title, selected in reversed(list(THEMES.items())):
        for node in root.findLayers():
            node.setItemVisibilityChecked(node.layer().name() in [TITLES[k] for k in selected])
        project.mapThemeCollection().insert(title,QgsMapThemeCollection.createThemeFromCurrentState(root,model))
    del model
    rect = QgsRectangle(*doc['bounds'])
    rect.scale(1.09)
    project.viewSettings().setDefaultViewExtent(QgsReferencedRectangle(rect,project.crs()))
    if not project.write():
        raise ValueError(project.error())
    project.clear()


def verify(doc, stage, out):
    project = QgsProject.instance()
    if not project.read(str(out/'Review.qgz')):
        raise ValueError(project.error())
    if (len(project.mapLayers()) != len(TITLES) or not project.crs().isValid()
            or project.crs().authid().startswith('EPSG') or
            project.crs().mapUnits()!=Qgis.DistanceUnit.Meters):
        raise ValueError('Unexpected grid or layers')
    layers = {}
    for key, name in TITLES.items():
        layer, = project.mapLayersByName(name)
        layers[key] = layer
        path = Path(layer.source().split('|')[0])
        if not layer.isValid() or path.resolve().parent!=out.resolve():
            raise ValueError('Broken relative source '+name)
        if key in ('pins','cuts','routes'):
            features = list(layer.getFeatures())
            if not layer.readOnly() or (key!='routes' and not layer.labelsEnabled()) or len(features)!=len(doc[key]):
                raise ValueError('Unexpected vector contents')
            for ft, spec in zip(features, doc[key], strict=True):
                coords = [spec['xy']] if key=='pins' else spec['line']
                if ft['name']!=spec['name'] or any(
                        math.dist([p.x(),p.y(),p.z()][:len(xy)],xy)>1e-7
                        for p,xy in zip(ft.geometry().vertices(),coords,strict=True)):
                    raise ValueError('Geometry mismatch')
        else:
            rect = layer.extent()
            if not np.allclose([rect.xMinimum(),rect.yMinimum(),rect.xMaximum(),rect.yMaximum()],
                               doc['bounds'],rtol=0,atol=1e-7):
                raise ValueError('Changed extent')
            image = gdal.Open(str(path)).ReadAsArray()
            if key in PALETTE:
                if not np.array_equal(image[3]>0, np.load(stage/(key+'.npy'),allow_pickle=False)>0):
                    raise ValueError('Coverage mismatch')
            elif not np.array_equal(image,gdal.Open(doc['images'][key]).ReadAsArray()):
                raise ValueError('Artwork changed')
    with sqlite3.connect((out/'review.gpkg').as_uri()+'?mode=ro',uri=True) as con:
        if con.execute('pragma integrity_check').fetchone()!=('ok',):
            raise ValueError('GeoPackage integrity check failed')
    visible = [n.layer() for n in project.layerTreeRoot().findLayers() if n.isVisible()]
    if visible != [layers[k] for k in ('pins','cuts','scene')]:
        raise ValueError('Default view mismatch')
    for (title,keys),name in zip(THEMES.items(),('Plan','Print','Coverage','Paths'),strict=True):
        chosen = [layers[k] for k in keys]
        if set(project.mapThemeCollection().mapThemeVisibleLayerIds(title))!={v.id() for v in chosen}:
            raise ValueError('Map theme mismatch')
        ms = QgsMapSettings()
        ms.setDestinationCrs(project.crs())
        ms.setExtent(project.viewSettings().defaultViewExtent())
        ms.setOutputSize(QSize(930,1060))
        ms.setBackgroundColor(project.backgroundColor())
        ms.setLayers(chosen)
        job = QgsMapRendererParallelJob(ms)
        job.start()
        job.waitForFinished()
        target = out/(name+'.png')
        if job.errors() or (not target.exists() and not job.renderedImage().save(str(target))):
            raise ValueError('Failed rendering '+name)
    project.clear()
    print('Verified 8 layers, 4 themes, local metres, geometry, pixel data, links and preview renders.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--verify',action='store_true')
    args = parser.parse_args()
    spec = json.loads((args.stage/'local.json').read_bytes())
    gdal.UseExceptions()
    ogr.UseExceptions()
    if os.environ.get('QGIS_PREFIX_PATH'):
        QgsApplication.setPrefixPath(os.environ['QGIS_PREFIX_PATH'],True)
    app = QgsApplication([],False)
    app.initQgis()
    try:
        if not args.verify:
            create(spec,args.stage,args.output.resolve())
        verify(spec,args.stage,args.output.resolve())
    finally:
        app.exitQgis()
