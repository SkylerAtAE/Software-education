import os
import requests
from flask import Flask, render_template, request
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
API_KEY = os.getenv('OPENWEATHER_API_KEY')

@app.route('/', methods=['GET', 'POST'])
def index():
    weather_data = None
    error = None

    if request.method == 'POST':
        city = request.form.get('city', '').strip()

        if not city:
            error = 'Please enter a city name.'
        else:
            try:
                url = f'https://api.openweathermap.org/data/2.5/weather?q={city}&units=metric&appid={API_KEY}'
                response = requests.get(url, timeout=5)
                print(f"API Status: {response.status_code}, Response: {response.text}")

                if response.status_code == 404:
                    error = f'City "{city}" not found. Please try another.'
                elif response.status_code == 200:
                    data = response.json()
                    weather_data = {
                        'city': data['name'],
                        'country': data['sys']['country'],
                        'temperature': round(data['main']['temp']),
                        'description': data['weather'][0]['description'].capitalize(),
                        'icon': data['weather'][0]['icon'],
                    }
                else:
                    error = f'API Error {response.status_code}. Please try again.'
            except requests.exceptions.RequestException as e:
                print(f"Request error: {e}")
                error = 'Network error. Please check your connection and try again.'
            except Exception as e:
                print(f"Error: {e}")
                error = 'An unexpected error occurred.'

    return render_template('index.html', weather=weather_data, error=error)

if __name__ == '__main__':
    app.run(debug=True)
