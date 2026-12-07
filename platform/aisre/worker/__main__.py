from aisre import dotenv


def build():
    dotenv.load()  # before the lifecycle imports: they read os.environ at import time
    from aisre.lifecycle import fix, investigate
    from aisre.worker import Worker
    fix._FIXER.check_config()  # raises RuntimeError naming every missing AISRE_* variable
    return Worker(handlers={**investigate.HANDLERS, **fix.HANDLERS})


if __name__ == "__main__":
    build().run_forever()
