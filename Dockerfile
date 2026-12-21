FROM python:3.12-slim
WORKDIR /app
COPY requirements*.txt .
RUN pip install --no-cache-dir -r requirements-extras.txt && useradd -m cricket && mkdir /data && chown cricket /data
COPY server.py extras.py create_admin.py .
COPY public public
USER cricket
ENV DATABASE=/data/match.db PORT=8080
EXPOSE 8080
CMD ["python","server.py"]
