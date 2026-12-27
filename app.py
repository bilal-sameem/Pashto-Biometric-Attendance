"""Start the attendance application:   python app.py   ->  http://127.0.0.1:5000"""
from attendance_app import create_app

app = create_app()

# use now to run the main
if __name__ == '__main__':
    # 127.0.0.1 = this computer only. Do not expose it on a network without a proper
    # production server and HTTPS.
    app.run(host='127.0.0.1', port=5000, debug=False)
