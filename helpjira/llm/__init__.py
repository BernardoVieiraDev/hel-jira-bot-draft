"""
Uso de LLM local (Ollama) no bot, em poucos pontos e com limites (ver AGENTS.md, "Princípios de LLM"):
  U1 desempate.py   — escolhe entre os top-4 candidatos na zona cinzenta do híbrido;
  U2 extracao.py    — preenche parâmetros obrigatórios que a extração normal não achou
                      (só pré-preenche; nunca dispara sozinho);
  U3 dois_pedidos.py — confirma mensagens com dois pedidos;
  U4 resumo.py      — resumo de uma linha para o admin (mensagens longas).
O LLM nunca decide sozinho uma ação. LLM_ATIVO=0 (padrão) desliga tudo.
"""
