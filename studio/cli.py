"""Headless tools: 0 success, 1 failed/unqualified, 2 invocation, 130 cancelled."""
import argparse
import json
from pathlib import Path
import sys
from .model import example
from .validation import ANALYSIS_KINDS, validate_batch, result_qualification,validate_analysis_settings


def main(argv=None) -> int:
    parser=argparse.ArgumentParser(description='Lens Studio headless optical tools')
    parser.add_argument('project',nargs='?');parser.add_argument('--analyze',action='store_true');parser.add_argument('--export');parser.add_argument('--example',default='Studio singlet');parser.add_argument('--run',choices=ANALYSIS_KINDS);parser.add_argument('--batch');parser.add_argument('--output',default='analysis-runs');parser.add_argument('--settings');parser.add_argument('--doctor',action='store_true');args=parser.parse_args(argv)
    try:
        if args.doctor:
            from .doctor import diagnose
            report=diagnose();print(json.dumps(report,indent=2));return 0 if report['healthy'] else 1
        if args.batch:
            from .analysis_runs import batch,serial
            try:specification=validate_batch(json.loads(Path(args.batch).read_text(encoding='utf8')))
            except (ValueError,OSError) as error:parser.error(str(error))
            rows=batch(specification,args.output);print(json.dumps(serial(rows),indent=2))
            return 0 if all(row['success'] for row in rows) else 1
        from .importing import import_project
        from .analysis_runs import execute,save_run,serial
        from . import exchange
        p=import_project(args.project).project if args.project else example(args.example)
        success=True
        if args.run:
            try:settings=json.loads(Path(args.settings).read_text(encoding='utf8')) if args.settings else {}
            except (ValueError,OSError) as error:parser.error(str(error))
            try:validate_analysis_settings(settings)
            except ValueError as error:parser.error(str(error))
            try:result=execute(p,args.run,settings)
            except ValueError as error:
                record={'error':str(error),'diagnostics':getattr(error,'diagnostics',{}),'qualified':False}
                print(save_run(p,args.run,settings,record,args.output,completion='failed'));raise
            print(save_run(p,args.run,settings,result,args.output));success=result_qualification(serial(result)) is not False
        if args.analyze:
            from .optics import analyze
            a=analyze(p);a.pop('spots',None);a.pop('pupils',None);print(json.dumps(serial(a),indent=2));success=success and result_qualification(serial(a)) is not False
        if args.export:
            ext=Path(args.export).suffix.lower();functions={'.lens':lambda p,f:p.save(f),'.zmx':exchange.write_zmx,'.agf':lambda p,f:exchange.write_agf(p.materials,f),'.txt':exchange.write_lenssim,'.svg':exchange.write_svg,'.pdf':exchange.write_pdf,'.csv':exchange.write_csv,'.dxf':exchange.write_dxf,'.step':exchange.write_step}
            if ext not in functions:parser.error('Unsupported export extension')
            from .storage import export_destination
            with export_destination(args.export) as staged:functions[ext](p,staged)
        return 0 if success else 1
    except (KeyboardInterrupt,InterruptedError):
        print('Interrupted',file=sys.stderr);return 130
    except (ValueError,OSError,RuntimeError) as error:
        print(str(error),file=sys.stderr);return 1


if __name__=='__main__':
    raise SystemExit(main())
