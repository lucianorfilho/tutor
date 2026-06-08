import os
import json
import re
import random
from flask import Flask, render_template, request, session, redirect, url_for
from werkzeug.utils import secure_filename
import pdfplumber
from PIL import Image
import pytesseract
import requests
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "tutor-coruja-secret-2024")
app.config["UPLOAD_FOLDER"] = "uploads"
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_URL     = "https://api.groq.com/openai/v1/chat/completions"

# Modelos confirmados na sua conta
GROQ_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-12b",
]

# ─────────────────────────────────────────────
#  TESSERACT — caminho para Windows
# ─────────────────────────────────────────────
import platform
if platform.system() == "Windows":
    pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}


def allowed_file(fname):
    return "." in fname and fname.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# ─────────────────────────────────────────────
#  GROQ — fallback entre modelos
# ─────────────────────────────────────────────
def call_groq(prompt: str, temperature: float = 0.3, max_tokens: int = 2000) -> str:
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    last_error = None
    for model in GROQ_MODELS:
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            resp = requests.post(GROQ_URL, headers=headers, json=payload, timeout=60)
            if not resp.ok:
                print(f"[GROQ] Modelo {model} retornou {resp.status_code}: {resp.text}")
                last_error = f"Modelo {model}: {resp.status_code} – {resp.text}"
                continue
            return resp.json()["choices"][0]["message"]["content"]
        except Exception as exc:
            print(f"[GROQ] Exceção com modelo {model}: {exc}")
            last_error = str(exc)
            continue
    raise Exception(f"Nenhum modelo disponível. Último erro: {last_error}")


# ─────────────────────────────────────────────
#  OCR
# ─────────────────────────────────────────────
def extract_text(filepath: str) -> str:
    ext = filepath.rsplit(".", 1)[1].lower()
    if ext == "pdf":
        txt = ""
        with pdfplumber.open(filepath) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    txt += t + "\n"
        return txt.strip()
    img = Image.open(filepath)
    return pytesseract.image_to_string(img, lang="por").strip()


# ─────────────────────────────────────────────
#  EMBARALHAR ALTERNATIVAS
# ─────────────────────────────────────────────
def embaralhar_alternativas(questoes: list) -> list:
    letras = ["A", "B", "C", "D"]
    for questao in questoes:
        alt_originais = questao["alternativas"]
        texto_correto = alt_originais[questao["resposta_correta"]]
        textos = list(alt_originais.values())
        random.shuffle(textos)
        novo_dict = {letras[i]: textos[i] for i in range(len(textos))}
        nova_letra = next(l for l, t in novo_dict.items() if t == texto_correto)
        questao["alternativas"]     = novo_dict
        questao["resposta_correta"] = nova_letra
    return questoes


# ─────────────────────────────────────────────
#  ROTAS
# ─────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


# ── DEBUG ─────────────────────────────────────
@app.route("/debug/modelos")
def debug_modelos():
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    try:
        r = requests.get(
            "https://api.groq.com/openai/v1/models", headers=headers, timeout=10
        )
        ids = [m["id"] for m in r.json().get("data", [])]
        return {"modelos_disponiveis": ids, "status": r.status_code}
    except Exception as e:
        return {"erro": str(e)}


# ── CORRIGIR PROVA ────────────────────────────
@app.route("/corrigir", methods=["POST"])
def corrigir():
    ano            = request.form.get("ano_escolar", "5º ano")
    tipo_documento = request.form.get("tipo_documento", "prova")  # "prova" ou "exercicio"
    file           = request.files.get("prova")

    if not file or not allowed_file(file.filename):
        return render_template(
            "index.html", erro_prova="Envie um arquivo PDF, JPG ou PNG."
        )

    filename = secure_filename(file.filename)
    filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    file.save(filepath)

    texto = extract_text(filepath)

    if not texto:
        return render_template(
            "index.html",
            erro_prova="Não consegui ler o arquivo. Tente uma imagem com melhor qualidade.",
        )

    texto = texto[:2500]

    # Prompt varia conforme o tipo de documento
    if tipo_documento == "exercicio":
        instrucao = (
            f"Você é a Tutor, uma coruja professora simpática que ajuda crianças do {ano} "
            f"do ensino fundamental a resolver exercícios de matemática, seguindo a BNCC do Brasil.\n\n"
            f"Abaixo está o texto extraído de um exercício ou lista de atividades.\n\n"
            f"Para cada questão:\n"
            f"1. Identifique o enunciado\n"
            f"2. Resolva passo a passo de forma clara e simples\n"
            f"3. Apresente a resposta correta\n"
            f"4. Dê uma dica ou explicação do conceito envolvido (máximo 3 frases)\n\n"
            f"Use exatamente este formato:\n"
            f"---\n"
            f"QUESTÃO [número]\n"
            f"Como resolver: [passo a passo]\n"
            f"Resposta: [resposta final]\n"
            f"Dica da Tutor: [explicação do conceito]\n"
            f"---\n\n"
            f"Texto do exercício:\n{texto}"
        )
    else:
        instrucao = (
            f"Você é a Tutor, uma coruja professora simpática que corrige provas de matemática "
            f"do {ano} seguindo a BNCC do Brasil.\n\n"
            f"Para cada questão da prova abaixo:\n"
            f"1. Identifique o enunciado e a resposta do aluno\n"
            f"2. Resolva e encontre a resposta correta\n"
            f"3. Diga se ACERTOU ou ERROU\n"
            f"4. Dê uma explicação simples e encorajadora (máximo 3 frases)\n\n"
            f"Use exatamente este formato:\n"
            f"---\n"
            f"QUESTÃO [número]\n"
            f"Resposta do aluno: [resposta]\n"
            f"Resposta correta: [resposta]\n"
            f"Status: ACERTOU ✅ ou ERROU ❌\n"
            f"Explicação: [explicação]\n"
            f"---\n\n"
            f"Texto da prova:\n{texto}"
        )

    try:
        correcao = call_groq(instrucao, temperature=0.2, max_tokens=2000)
    except Exception as e:
        correcao = f"Ocorreu um erro ao consultar a IA: {e}"

    return render_template(
        "resultado_prova.html",
        ano=ano,
        tipo_documento=tipo_documento,
        correcao=correcao
    )


# ── QUIZ ──────────────────────────────────────
@app.route("/quiz", methods=["GET", "POST"])
def quiz():
    if request.method == "GET":
        return render_template("index.html", aba_ativa="quiz")

    ano    = request.form.get("ano_escolar_quiz", "5º ano")
    opcao  = request.form.get("opcao_topicos", "texto")
    topicos = ""

    if opcao == "texto":
        topicos = request.form.get("topicos_texto", "").strip()
    else:
        file = request.files.get("img_topicos")
        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            file.save(filepath)
            topicos = extract_text(filepath)

    if not topicos:
        return render_template(
            "index.html", aba_ativa="quiz", erro_quiz="Informe os tópicos de estudo."
        )

    topicos = topicos[:400]

    prompt = (
        f"Crie 10 questões de múltipla escolha de matemática para alunos do {ano} "
        f"do ensino fundamental brasileiro (BNCC) sobre: {topicos}.\n"
        f"Regras:\n"
        f"- Cada questão tem 4 alternativas: A, B, C, D\n"
        f"- Linguagem simples para crianças\n"
        f"- Distribua as respostas corretas entre A, B, C e D de forma variada\n"
        f"- Inclua explicação curta para cada resposta correta\n"
        f"- Responda APENAS com JSON válido, sem texto antes ou depois\n\n"
        f'{{"questoes":['
        f'{{"numero":1,"enunciado":"...","alternativas":{{"A":"...","B":"...","C":"...","D":"..."}},'
        f'"resposta_correta":"B","explicacao":"..."}}'
        f"]}}"
    )

    try:
        resposta_raw = call_groq(prompt, temperature=0.5, max_tokens=2500)
        print("[GROQ RAW]", resposta_raw[:300])

        match = re.search(r'\{[\s\S]*\}', resposta_raw)
        if not match:
            raise Exception("JSON não encontrado na resposta.")

        dados    = json.loads(match.group())
        questoes = dados.get("questoes", [])

        if not questoes:
            raise Exception("Lista de questões vazia.")

        # Embaralha as alternativas de cada questão
        questoes = embaralhar_alternativas(questoes)

    except json.JSONDecodeError as e:
        return render_template(
            "index.html", aba_ativa="quiz", erro_quiz=f"JSON inválido: {e}"
        )
    except Exception as e:
        return render_template(
            "index.html", aba_ativa="quiz", erro_quiz=f"Erro ao gerar o quiz: {e}"
        )

    session["questoes"]  = questoes
    session["ano_quiz"]  = ano
    session["acertos"]   = 0
    session["atual"]     = 0
    session["respostas"] = []

    return redirect(url_for("quiz_pergunta"))


# ── QUIZ — PERGUNTA ───────────────────────────
@app.route("/quiz/pergunta", methods=["GET", "POST"])
def quiz_pergunta():
    questoes = session.get("questoes", [])
    atual    = session.get("atual", 0)

    if not questoes:
        return redirect(url_for("index"))

    if request.method == "POST":
        resposta_aluno = request.form.get("resposta", "")
        questao_atual  = questoes[atual]
        correta        = questao_atual["resposta_correta"]
        acertou        = resposta_aluno.upper() == correta.upper()

        historico = session.get("respostas", [])
        historico.append({
            "numero":           questao_atual["numero"],
            "enunciado":        questao_atual["enunciado"],
            "alternativas":     questao_atual["alternativas"],
            "resposta_aluno":   resposta_aluno,
            "resposta_correta": correta,
            "acertou":          acertou,
            "explicacao":       questao_atual["explicacao"],
        })
        session["respostas"] = historico

        if acertou:
            session["acertos"] = session.get("acertos", 0) + 1

        proxima = atual + 1
        session["atual"] = proxima

        if proxima >= len(questoes):
            return redirect(url_for("quiz_resultado"))

        return redirect(url_for("quiz_pergunta"))

    if atual >= len(questoes):
        return redirect(url_for("quiz_resultado"))

    questao = questoes[atual]
    total   = len(questoes)

    return render_template(
        "quiz.html",
        questao=questao,
        atual=atual + 1,
        total=total,
        progresso=int((atual / total) * 100),
    )


# ── QUIZ — RESULTADO ──────────────────────────
@app.route("/quiz/resultado")
def quiz_resultado():
    acertos   = session.get("acertos", 0)
    total     = len(session.get("questoes", []))
    respostas = session.get("respostas", [])

    if total == 0:
        return redirect(url_for("index"))

    percentual = round((acertos / total) * 100)

    if percentual >= 80:
        nivel    = "otimo"
        mensagem = "Incrível! Você está arrasando na matemática! 🌟"
        emoji    = "🏆"
    elif percentual >= 50:
        nivel    = "bom"
        mensagem = "Muito bem! Você está no caminho certo. Continue praticando! 💪"
        emoji    = "⭐"
    else:
        nivel    = "melhorar"
        mensagem = "Não desanime! Errando a gente aprende. Vamos revisar juntos! 📚"
        emoji    = "🦉"

    return render_template(
        "quiz.html",
        resultado=True,
        acertos=acertos,
        total=total,
        percentual=percentual,
        nivel=nivel,
        mensagem=mensagem,
        emoji=emoji,
        respostas=respostas,
    )


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)