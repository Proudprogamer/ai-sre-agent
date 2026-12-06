from aisre.worker import Worker

if __name__ == "__main__":
    # ponytail: no handlers registered yet; T09/T10 fill Worker.handlers (stage -> callable).
    Worker().run_forever()
