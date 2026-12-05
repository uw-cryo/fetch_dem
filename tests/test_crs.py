"""Offline tests of the CRS declarations and the pixel window. No network or API key needed."""
import pytest
from pyproj import CRS

from fetch_dem import opentopo_utils as ot

MICHIGAN = [-85.44, 42.37, -85.32, 42.47]
ITRF2014_DATUM = "International Terrestrial Reference Frame 2014"


def test_every_demtype_resolves():
    for demtype in ot.DEMTYPES:
        for kwargs in ({}, dict(local_utm=True)):
            c = ot.get_target_crs(demtype, MICHIGAN, **kwargs)
            declared = ot.PRODUCTS[ot.LOCAL_ELLIPSOIDAL.get(demtype, demtype)]["frame"] is not None
            assert (c["src"] is not None) == declared
            if declared:
                # every declared output is 3D: ellipsoidal, or horizontal + vertical
                assert len(c["dst"].axis_info) == 3
                assert c["ellipsoidal"] == (not c["dst"].is_compound)
            assert c["convert"] == (demtype in ot.LOCAL_ELLIPSOIDAL)


def test_locally_converted_types_have_a_geoid_base():
    for demtype, base in ot.LOCAL_ELLIPSOIDAL.items():
        assert demtype not in ot.PRODUCTS
        assert ot.PRODUCTS[base]["vertical"] is not None


def test_cop30_e_geographic_is_itrf2014_3d():
    c = ot.get_target_crs("COP30_E", MICHIGAN)
    src, dst, dst_2d, ellipsoidal, reproject = (c['src'], c['dst'], c['dst_2d'], c['ellipsoidal'], c['reproject'])
    assert ellipsoidal and not reproject
    assert dst.to_epsg() == 7912 and src.to_epsg() == 7912
    assert dst_2d.to_epsg() == 9000


def test_cop30_geographic_is_itrf2014_plus_egm2008():
    c = ot.get_target_crs("COP30", MICHIGAN)
    src, dst, dst_2d, ellipsoidal, reproject = (c['src'], c['dst'], c['dst_2d'], c['ellipsoidal'], c['reproject'])
    assert not ellipsoidal and not reproject
    assert dst.is_compound and src == dst
    assert [c.to_epsg() for c in dst.sub_crs_list] == [9000, 3855]


def test_cop30_e_local_utm_is_rebuilt_on_itrf2014():
    c = ot.get_target_crs("COP30_E", MICHIGAN, local_utm=True)
    src, dst, dst_2d, ellipsoidal, reproject = (c['src'], c['dst'], c['dst_2d'], c['ellipsoidal'], c['reproject'])
    assert ellipsoidal and reproject
    assert dst.is_projected and len(dst.axis_info) == 3
    assert dst.datum.name == ITRF2014_DATUM
    assert dst_2d.coordinate_operation.name == "UTM zone 16N"
    assert len(dst_2d.axis_info) == 2 and dst_2d.datum.name == ITRF2014_DATUM
    # same UTM zone parameters as the WGS84 zone (the ellipsoid is GRS80 instead of WGS84, a sub-millimeter difference)
    params = lambda crs: [(p.name, p.value) for p in crs.coordinate_operation.params]
    assert params(dst_2d) == params(CRS.from_epsg(32616))


def test_out_proj_wgs84_utm_is_rebuilt_on_itrf2014_for_copernicus_only():
    c = ot.get_target_crs("COP90", MICHIGAN, proj="EPSG:32616")
    _, dst, dst_2d, _, _ = (c['src'], c['dst'], c['dst_2d'], c['ellipsoidal'], c['reproject'])
    assert dst.sub_crs_list[0].datum.name == ITRF2014_DATUM
    assert dst.sub_crs_list[1].to_epsg() == 3855
    c = ot.get_target_crs("SRTMGL1", MICHIGAN, proj="EPSG:32616")
    _, dst, dst_2d, _, _ = (c['src'], c['dst'], c['dst_2d'], c['ellipsoidal'], c['reproject'])
    assert dst.sub_crs_list[0].to_epsg() == 32616
    assert dst.sub_crs_list[1].to_epsg() == 5773


def test_local_ellipsoidal_types_convert_from_the_geoid():
    c = ot.get_target_crs("NASADEM_E", MICHIGAN)
    src, dst, _, ellipsoidal, reproject = (c['src'], c['dst'], c['dst_2d'], c['ellipsoidal'], c['reproject'])
    assert ellipsoidal and not reproject
    assert [c.to_epsg() for c in src.sub_crs_list] == [4326, 5773]
    assert dst.to_epsg() == 4979
    c = ot.get_target_crs("COP90_E", MICHIGAN)
    src, dst, _, ellipsoidal, _ = (c['src'], c['dst'], c['dst_2d'], c['ellipsoidal'], c['reproject'])
    assert [c.to_epsg() for c in src.sub_crs_list] == [9000, 3855]
    assert dst.to_epsg() == 7912


def test_product_without_declared_crs_is_passed_through():
    c = ot.get_target_crs("GEDI_L3", MICHIGAN)
    src, dst, dst_2d, ellipsoidal, reproject = (c['src'], c['dst'], c['dst_2d'], c['ellipsoidal'], c['reproject'])
    assert src is None and dst is None and not ellipsoidal and not reproject
    c = ot.get_target_crs("GEDI_L3", MICHIGAN, local_utm=True)
    src, dst, dst_2d, ellipsoidal, reproject = (c['src'], c['dst'], c['dst_2d'], c['ellipsoidal'], c['reproject'])
    assert src is None and dst.to_epsg() == 32616 and reproject


def test_out_proj_must_be_2d():
    with pytest.raises(ValueError):
        ot.get_target_crs("COP30_E", MICHIGAN, proj="EPSG:4979")
    with pytest.raises(ValueError):
        ot.get_target_crs("COP30", MICHIGAN, proj="EPSG:32616+3855")


def test_utm_zone_lookup():
    assert ot.get_utm_crs(MICHIGAN) == "EPSG:32616"
    assert ot.get_utm_crs([-19.2, 64.0, -18.9, 64.1]) == "EPSG:32627"
    assert ot.get_utm_crs([170.0, -45.0, 170.2, -44.8]) == "EPSG:32759"


def test_window_matches_the_api_grid():
    # global 1 arc-second, pixel-centered grid; the API returned 432 x 360 with this origin for these bounds
    res = 1.0 / 3600.0
    xoff, yoff, xsize, ysize = ot.get_window(MICHIGAN, -180.0 - res / 2, 84.0 + res / 2, res, res)
    assert (xsize, ysize) == (432, 360)
    assert -180.0 - res / 2 + xoff * res == pytest.approx(-85.4401389, abs=1e-7)
    assert 84.0 + res / 2 - yoff * res == pytest.approx(42.4701389, abs=1e-7)


def test_get_dem_rejects_bad_arguments_before_any_request():
    with pytest.raises(ValueError):
        ot.get_dem("NOT_A_DEM", MICHIGAN)
    with pytest.raises(ValueError):
        ot.get_dem("COP30", MICHIGAN, source="ftp")
    with pytest.raises(ValueError):
        ot.get_dem("COP30", [MICHIGAN[2], MICHIGAN[1], MICHIGAN[0], MICHIGAN[3]])


def test_wgs84_definitions_without_epsg_ensemble_are_rebuilt_on_itrf2014():
    ref = ot.get_target_crs("COP30_E", MICHIGAN, proj="EPSG:32616")["dst_2d"]
    for proj in ("+proj=utm +zone=16 +datum=WGS84", "+proj=utm +zone=16 +ellps=WGS84"):
        dst_2d = ot.get_target_crs("COP30_E", MICHIGAN, proj=proj)["dst_2d"]
        assert dst_2d.datum.name == ITRF2014_DATUM
        assert dst_2d.coordinate_operation.to_proj4() == ref.coordinate_operation.to_proj4()
    assert ot.get_target_crs("COP30", MICHIGAN, proj="ESRI:102100")["dst_2d"].datum.name == ITRF2014_DATUM
    assert not ot.is_wgs84(CRS.from_epsg(6345)) and not ot.is_wgs84(CRS.from_epsg(4269))


def test_other_datum_is_kept_and_geoid_output_is_not_a_conversion():
    c = ot.get_target_crs("COP30", MICHIGAN, proj="EPSG:6345")
    assert c["reproject"] and not c["convert"] and not c["ellipsoidal"]
    assert c["dst"].sub_crs_list[0].to_epsg() == 6345 and c["dst"].sub_crs_list[1].to_epsg() == 3855
    # the warp for geoid output uses these 2D CRSs only, so the height cannot pass through a 3D datum shift
    assert len(c["src_2d"].axis_info) == 2 and len(c["dst_2d"].axis_info) == 2


def test_vertical_preflight_raises_without_the_geoid_grid(monkeypatch):
    import pyproj.transformer

    class NoGrid:
        best_available = False

        def __init__(self, *args, **kwargs):
            pass

    c = ot.get_target_crs("COP90_E", MICHIGAN)
    monkeypatch.setattr(pyproj.transformer, "TransformerGroup", NoGrid)
    with pytest.raises(RuntimeError, match="geoid grid"):
        ot.check_vertical_transform(c["src"], c["dst"], MICHIGAN)


def test_api_key_is_removed_from_network_errors(monkeypatch, tmp_path):
    import requests

    key = "abcdef0123456789secret"

    def fail(url, params=None, **kwargs):
        raise requests.ConnectionError(f"Max retries exceeded with url: /API/globaldem?API_Key={params['API_Key']}")

    monkeypatch.setattr(requests, "get", fail)
    with pytest.raises(RuntimeError) as err:
        ot.fetch_api("COP30", MICHIGAN, key, str(tmp_path / "x.tif"))
    assert key not in str(err.value) and "<apikey>" in str(err.value)
    assert err.value.__cause__ is None and err.value.__suppress_context__


def test_native_tile_trigger():
    cop, srtm = ot.PRODUCTS["COP30"], ot.PRODUCTS["SRTMGL1"]
    assert not ot.use_native_tiles(cop, MICHIGAN)
    assert ot.use_native_tiles(cop, [7.0, 49.9, 7.2, 50.0])
    assert ot.use_native_tiles(cop, [-70.0, -52.0, -69.8, -51.8])
    assert not ot.use_native_tiles(srtm, [7.0, 55.0, 7.2, 55.2])


def test_exception_state_is_scoped_to_the_calling_thread(monkeypatch):
    """get_dem() raises GDAL errors as exceptions without changing the state seen by other threads or the caller"""
    import threading
    from osgeo import gdal, osr
    if not hasattr(gdal, "ExceptionMgr"):
        pytest.skip("GDAL before 3.7 has a process-wide exception state")
    seen = {}
    started, release = threading.Event(), threading.Event()

    def fake_get_dem(*args):
        seen["inside"] = (gdal.GetUseExceptions(), osr.GetUseExceptions())
        started.set()
        release.wait(5)
        raise RuntimeError("fail on purpose")

    monkeypatch.setattr(ot, "_get_dem", fake_get_dem)
    # The main thread reads the process-wide state, which the call must leave alone
    prev = (gdal.GetUseExceptions(), osr.GetUseExceptions())
    gdal.DontUseExceptions()
    osr.DontUseExceptions()
    try:
        errors = []

        def run():
            try:
                ot.get_dem("COP30", MICHIGAN)
            except RuntimeError as e:
                errors.append(e)

        t = threading.Thread(target=run)
        t.start()
        started.wait(5)
        seen["other"] = (gdal.GetUseExceptions(), osr.GetUseExceptions())
        release.set()
        t.join(5)
        seen["after"] = (gdal.GetUseExceptions(), osr.GetUseExceptions())
    finally:
        if prev[0]:
            gdal.UseExceptions()
        if prev[1]:
            osr.UseExceptions()
    assert seen["inside"] == (1, 1)
    assert seen["other"] == (0, 0)
    assert len(errors) == 1
    assert seen["after"] == (0, 0)
