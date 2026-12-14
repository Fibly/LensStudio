import sys,traceback,os
from pathlib import Path
if __name__=='__main__':
    if '--defaults16-validate' in sys.argv:
        profile=Path(sys.argv[sys.argv.index('--defaults16-validate')+1]).resolve()/'profile'
        os.environ['LOCALAPPDATA']=str(profile/'local')
        os.environ['LENSSTUDIO_SETTINGS_DIR']=str(profile/'settings')
    if '--cpu' in sys.argv:os.environ['LENSSTUDIO_BACKEND']='cpu'
    from studio.runtime import configure_logging
    configure_logging()
    from studio.startup import enable_fault_log
    fault_log=enable_fault_log()
    cli_flags = {'--doctor', '--analyze', '--export', '--run', '--batch', '--settings', '--output', '--example'}
    if '--capability-probe' in sys.argv:
        from studio.startup import probe
        raise SystemExit(probe(sys.argv[sys.argv.index('--capability-probe')+1],sys.argv[sys.argv.index('--probe-output')+1]))
    elif Path(sys.executable).stem.casefold() == 'lensstudio-cli' or any(arg in cli_flags for arg in sys.argv[1:]):
        from studio.cli import main as headless
        raise SystemExit(headless([arg for arg in sys.argv[1:] if arg != '--cpu']))
    elif '--ui-self-test' in sys.argv:
        from studio.ui.selftest import run
        run(Path(sys.argv[sys.argv.index('--ui-self-test')+1]))
    elif '--self-test' in sys.argv:
        from studio.selftest import run
        directory=Path(sys.argv[sys.argv.index('--self-test')+1]);directory.mkdir(parents=True,exist_ok=True)
        try:run(directory)
        except Exception:
            (directory/'error.txt').write_text(traceback.format_exc());raise
    else:
        try:
            if not any(flag in sys.argv for flag in ('--startup-worker','--smoke','--help15-validate','--preview8-validate','--stability9-validate','--navigation10-validate','--defaults16-validate')):
                from studio.startup import supervise
                raise SystemExit(supervise(sys.argv[1:]))
            from studio.app import main
            main()
        except Exception:
            from studio.runtime import user_directory
            log=user_directory()/'startup-error.log'
            log.write_text(traceback.format_exc(),encoding='utf8')
            if '--smoke' in sys.argv:sys.exit(1)
            raise
