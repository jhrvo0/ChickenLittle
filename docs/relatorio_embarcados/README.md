# Relatório de Sistemas Embarcados (formato SBC)

Fonte do relatório entregue em [`../Projeto_Embarcados_Grupo5.pdf`](../Projeto_Embarcados_Grupo5.pdf), no template LaTeX oficial da SBC (`sbc-template.sty` e `sbc.bst`, sem alterações).

Para gerar o PDF, nesta pasta (TeX Live ou TinyTeX com `caption`, `subcaption`, `listings`, `booktabs`, `babel-portuges` e as fontes `times`/`helvetic`/`courier`):

```
pdflatex relatorio && bibtex relatorio && pdflatex relatorio && pdflatex relatorio
cp relatorio.pdf ../Projeto_Embarcados_Grupo5.pdf
```

Os números do texto vêm das evidências versionadas: [`../evidencias/embarcados-2026-12-02/`](../evidencias/embarcados-2026-12-02/) (IPv6 e ensaio MQTT inicial), [`../evidencias/embarcados-2026-12-03/`](../evidencias/embarcados-2026-12-03/) (ensaio longo de MQTT e DIAG na placa) e [`../../reports/experimento/`](../../reports/experimento/) (modelos).
