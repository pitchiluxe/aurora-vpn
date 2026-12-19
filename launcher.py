if __name__ == '__main__':
    import sys
    if len(sys.argv)==3 and sys.argv[1]=='--diagnose':
        import json
        from pathlib import Path
        from aurora.diagnostics import diagnose
        report=diagnose()
        Path(sys.argv[2]).write_text(json.dumps(report,indent=2),encoding='utf-8')
        sys.exit(0 if report['success'] else 1)
    else:
        from aurora.ui import main
        main()
