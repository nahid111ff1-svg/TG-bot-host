import os
from app import app

port = int(os.environ.get("SERVER_PORT", os.environ.get("PORT", 26495)))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=port)