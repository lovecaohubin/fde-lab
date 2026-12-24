FROM python:3.11-slim
WORKDIR /app
COPY app.py /app/app.py
COPY knowledge /app/knowledge
EXPOSE 8000
# 零 pip 依赖，便于实验 F2 用 --network none 验证离线可启动
CMD ["python3", "app.py"]
