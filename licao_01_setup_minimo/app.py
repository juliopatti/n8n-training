from flask import Flask, request, jsonify

app = Flask(__name__)


@app.post("/webhook")
def webhook():
    payload = request.get_json(silent=True)
    print(f"[webhook] recebi: {payload}")
    return jsonify({"received": payload}), 200


if __name__ == "__main__":
    app.run(port=8000, debug=True)
