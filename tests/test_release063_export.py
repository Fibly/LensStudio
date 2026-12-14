import numpy as np


def test_display_exposure_changes_png_but_preserves_linear_exr(tmp_path):
    from studio.render import save_image
    from PIL import Image
    import OpenEXR
    data=np.full((2,3,3),.5,dtype=np.float32);png=tmp_path/'display.png';exr=tmp_path/'linear.exr'
    save_image(png,data,exposure=1.);save_image(exr,data,exposure=1.)
    np.testing.assert_array_equal(np.asarray(Image.open(png)),np.full((2,3,3),186,dtype=np.uint8))
    np.testing.assert_array_equal(OpenEXR.File(str(exr)).channels()['RGB'].pixels,data)
