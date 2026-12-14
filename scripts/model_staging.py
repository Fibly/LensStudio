"""Fresh model outputs keep installed bundles and prior evidence immutable."""
from pathlib import Path
import math


def output_directory(path):
    output=Path(path).resolve()
    assets=(Path(__file__).resolve().parents[1]/'studio/assets').resolve()
    if output==assets or assets in output.parents:
        raise ValueError('Model training and qualification require a staging directory outside installed assets')
    if output.exists() and (not output.is_dir() or next(output.iterdir(),None) is not None):
        raise ValueError('The output already exists and is not empty; choose a fresh staging directory')
    return output


def reference_wavelength(row,previous=None):
    reference=row.get('prescription',{}).get('analysis',{}).get('reference_wavelength',.5875618)
    if isinstance(reference,bool) or not isinstance(reference,(int,float)) or not math.isfinite(reference) or reference<=0:
        raise ValueError('Invalid analysis reference wavelength in the corpus')
    if previous is not None and reference!=previous:
        raise ValueError('The descriptor cannot distinguish mixed analysis reference wavelengths')
    return float(reference)
