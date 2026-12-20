FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt requirements-data.txt ./
COPY recommender/requirements-recommender.txt ./requirements-recommender.txt
RUN pip install --no-cache-dir -r requirements.txt -r requirements-data.txt -r requirements-recommender.txt
COPY app.py db.py queries.py auth.py messaging.py accounts.py profiles.py discovery.py admin.py mailer.py ./
COPY recommender ./recommender
COPY templates ./templates
COPY static ./static
COPY scripts ./scripts
COPY tests ./tests
COPY sql ./sql
COPY data/manifest.json ./data/manifest.json
EXPOSE 5001
CMD ["flask", "--app", "app", "run", "--host=0.0.0.0", "--port=5001"]
