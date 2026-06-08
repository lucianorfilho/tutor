FROM python:3.11-slim

# Instala o Tesseract com suporte ao português
RUN apt-get update && apt-get install -y \
    tesseract-ocr \
    tesseract-ocr-por \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender-dev \
    libgl1-mesa-glx \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Define o diretório de trabalho
WORKDIR /app

# Copia e instala dependências Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copia o restante do projeto
COPY . .

# Cria pasta de uploads
RUN mkdir -p uploads

# Expõe a porta
EXPOSE 10000

# Inicia o app
CMD ["gunicorn", "app:app", "--bind", "0.0.0.0:10000"]