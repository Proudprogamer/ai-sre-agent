from aisre import dotenv

if __name__ == "__main__":
    dotenv.load()
    from aisre.api import create_app
    create_app().run(host="127.0.0.1", port=8000)
