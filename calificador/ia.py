"""Consultas al modelo de IA. Se usará al implementar la revisión de las entregas."""
from openai import OpenAI


def obtener_respuesta(prompt):
    response = OpenAI().chat.completions.create(
        model="gpt-5.6-terra",
        messages=[
            {"role": "user", "content": prompt}
        ],
    )
    return response.choices[0].message.content
