# MotionLab: classificação de gestos sem contato com validação por participante e pipeline de MLOps

João Henrique R. V. de Oliveira, Antônio Jose Paes de Andrade Junior, Marco Antônio Maciel, Jorge Dias, João Pedro Rodrigues

CESAR School – Recife, PE – Brasil

`PREENCHER: e-mails dos cinco autores`

**Abstract.** MotionLab classifies four hand gestures from ultrasonic and infrared readings of an ESP32. On simulated data from twelve participants, we compare a logistic regression baseline and five model families using participant-grouped validation, grid search and a held-out test set. A compact MLP reached a macro F1 of 0.970 on the test set and the baseline 0.953, with no significant difference across validation folds (Wilcoxon, p = 0.625). Data arrive over MQTT and are stored in PostgreSQL; Airflow retrains, tracks experiments in MLflow and publishes the model to an API and a dashboard, all with one Docker Compose command. Results describe the simulator, not physical performance.

**Resumo.** O MotionLab classifica quatro gestos da mão com leituras de ultrassom e infravermelho de uma ESP32. Com dados simulados de doze participantes, comparamos um baseline de regressão logística e cinco famílias de modelos com validação agrupada por participante, Grid Search e teste reservado. Uma MLP compacta obteve F1-macro de 0,970 no teste e o baseline, 0,953, sem diferença significativa nos folds de validação (Wilcoxon, p = 0,625). Os dados chegam por MQTT e ficam em PostgreSQL; o Airflow retreina, registra experimentos no MLflow e publica o modelo para uma API e um dashboard, tudo com um comando do Docker Compose. Os resultados descrevem o simulador, não o desempenho físico.

## 1. Introdução

Interfaces por gestos sem contato precisam distinguir aproximação, afastamento, permanência e ausência de ação sem disparar comandos indesejados. O MotionLab usa uma ESP32 com um sensor ultrassônico HC-SR04 e um sensor infravermelho TCRT5000, lidos a cada 70 ms, para reconhecer quatro classes: NEUTRAL (repouso), APPROACH (aproximar), RETREAT (afastar) e HOLD (segurar). As leituras seguem por USB para o dashboard local e por MQTT para o pipeline de dados.

Este relatório descreve a solução de ponta a ponta: a análise exploratória do dataset bootstrap, o tratamento dos dados, o protocolo de validação, a comparação de modelos com teste estatístico e a operação com MQTT, PostgreSQL, Airflow, MLflow, API de inferência, dashboard e Docker. Duas decisões orientam o trabalho. A primeira é separar os dados sempre por participante, porque janelas vizinhas da mesma pessoa são quase idênticas. A segunda é comparar os modelos com um baseline forte, para saber quanto do resultado vem do modelo e quanto vem dos atributos.

Todos os dados usados aqui são simulados. Os números medem o quanto os modelos aprendem o simulador do projeto, e não o desempenho com pessoas e sensores reais. O texto mantém essa distinção em todas as seções, e a Seção 7 lista o que falta para uma validação física.

## 2. Dados e análise exploratória

O dataset bootstrap, versionado no repositório, foi gerado pelo simulador do projeto com semente 42: 4.303 leituras de doze participantes simulados, duas sessões cada, no mesmo período de 70 ms do firmware. Cada sessão alterna trechos de repouso e episódios dos três gestos, com 12 a 16 leituras por episódio (cerca de 1 s). Cada participante tem um deslocamento de distância e uma velocidade próprios, de modo que os grupos não são idênticos.

Antes de qualquer gráfico, dois participantes (sim_p04 e sim_p10) foram reservados para o teste final. A análise exploratória e todas as escolhas de modelagem usam só os dez participantes de desenvolvimento, porque decisões tomadas olhando o teste deixariam a avaliação final otimista.

As leituras são agrupadas em janelas de dez amostras (0,7 s) com passo de duas. De cada janela saem onze atributos, todos calculáveis na ESP32 com aritmética simples: menor, maior, média e desvio da distância filtrada (*d_min*, *d_max*, *d_mean*, *d_std*); variação total (*d_delta*); velocidade média e de pico (*v_mean*, *v_peak*); inclinação da reta ajustada (*trend_slope*); inversões de sentido (*sign_inversions*); fração de detecções do infravermelho (*ir_active_ratio*) e fração de leituras sem eco (*invalid_ratio*). São 1.918 janelas, das quais 1.598 no desenvolvimento. A Tabela 1 resume os atributos nesse conjunto.

**Tabela 1. Estatísticas descritivas dos onze atributos no desenvolvimento**

| Atributo (unidade) | Média | Desvio | Mínimo | Mediana | Máximo |
|:---|---:|---:|---:|---:|---:|
| d_min (cm) | 35,44 | 24,61 | 10,26 | 23,10 | 100,00 |
| d_max (cm) | 73,97 | 21,08 | 13,06 | 77,23 | 100,00 |
| d_mean (cm) | 55,34 | 22,98 | 12,63 | 55,56 | 100,00 |
| d_std (cm) | 14,23 | 10,72 | 0,00 | 13,53 | 39,91 |
| d_delta (cm) | −0,21 | 44,71 | −87,20 | 0,44 | 88,93 |
| v_mean (cm/s) | −0,29 | 70,96 | −138,42 | 0,70 | 142,97 |
| v_peak (cm/s) | 1,90 | 434,41 | −843,40 | 6,11 | 825,83 |
| trend_slope (cm/s) | −0,29 | 74,29 | −182,73 | 0,47 | 176,42 |
| sign_inversions | 0,39 | 0,62 | 0,00 | 0,00 | 3,00 |
| ir_active_ratio | 0,02 | 0,08 | 0,00 | 0,00 | 0,90 |
| invalid_ratio | 0,05 | 0,07 | 0,00 | 0,00 | 0,30 |

As escalas são muito diferentes: o desvio vai de 0,07 a 434. Sem padronização, um modelo baseado em distância entre pontos seria dominado pela velocidade de pico. Essa velocidade chega a 843 cm/s em módulo, valor que não é o de uma mão: é o salto entre um trecho e outro dividido por 70 ms, primeiro sinal de que as transições pesam nos atributos. As distâncias param em 100 cm por causa do limite aplicado no filtro (Seção 3).

A Figura 1 mostra que NEUTRAL concentra 845 das 1.598 janelas (52,9%), e cada gesto tem de 242 a 257. Um classificador que respondesse sempre NEUTRAL acertaria mais da metade das janelas sem reconhecer nenhum gesto. Por isso a métrica principal é o F1-macro, que dá o mesmo peso às quatro classes, acompanhado da taxa de falsos acionamentos em NEUTRAL, o erro mais incômodo para quem usa o sistema.

![Janelas por classe](figuras-am/01_classes.png)

**Figura 1. Janelas por classe nos dez participantes de desenvolvimento**

Na Figura 2, trechos de repouso, com a mão longe (60 a 110 cm), alternam com episódios curtos na zona ativa, abaixo de 50 cm. A passagem de um trecho para o outro é um salto instantâneo de dezenas de centímetros. É uma simplificação do simulador: uma mão de verdade percorre o caminho entre as duas posições. Como os episódios têm de 12 a 16 leituras e a janela tem 10, de 57% a 66% das janelas mantidas, conforme a classe, contêm de uma a quatro leituras do trecho vizinho. Em boa parte, portanto, os modelos aprendem a reconhecer a assinatura desse salto, e não só o movimento do gesto. Esta é a principal ressalva de toda a modelagem.

![Sessão de exemplo](figuras-am/02_trace.png)

**Figura 2. Sessão simulada de exemplo: distância ao longo do tempo, com os trechos de cada gesto, as leituras sem eco e as detecções do infravermelho**

A Figura 3 mostra que o nível da distância separa o repouso dos gestos: a mediana de *d_mean* é 72 cm em NEUTRAL e fica entre 27 e 36 cm nos gestos. A direção distingue os gestos entre si: a mediana de *d_delta* é −26 cm em APPROACH e +6 cm em RETREAT. Nenhum atributo separa as quatro classes sozinho, o que justifica classificar janelas com vários atributos em vez de leituras isoladas.

![Atributos por classe](figuras-am/03_features.png)

**Figura 3. Distribuição de atributos por classe no desenvolvimento**

A Figura 4 mostra que 4,8% das leituras não tiveram eco. A taxa é de 7,1% em NEUTRAL e de 1,3% a 2,6% nos gestos, e entre as sessões vai de 1,7% a 8,8%. Como a taxa depende da classe, a fração de falhas da janela é informativa e entra como atributo, em vez de ser só corrigida. As falhas vêm isoladas ou em pares, nunca três seguidas, o que sustenta a regra de repetir a última leitura válida por até duas leituras.

![Leituras sem eco](figuras-am/04_invalid.png)

**Figura 4. Leituras sem eco por classe e por sessão no desenvolvimento**

A Figura 5 mostra correlação 1,00 entre *v_mean* e *d_delta*, e seis pares acima de 0,90: os quatro atributos de direção formam um único bloco de informação, praticamente independente do bloco de nível da distância. A redundância não prejudica árvores nem modelos regularizados, mas indica espaço para reduzir atributos no firmware. A análise também mostrou que, no dataset simulado, o infravermelho é função exata da distância (ativo em todas as leituras a 13 cm ou menos, e só nelas); no hardware ele responde à refletância da superfície e pode discordar do ultrassom.

![Correlação entre atributos](figuras-am/05_correlations.png)

**Figura 5. Correlação de Pearson entre os onze atributos no desenvolvimento**

## 3. Tratamento dos dados e protocolo de validação

**Valores ausentes.** Leituras sem eco ou fora da faixa física do sensor (2 a 400 cm) são tratadas como ausentes. Não imputamos média nem mediana do dataset: isso usaria informação de outras sessões e não poderia ser repetido na ESP32, que só conhece o passado. Um filtro causal repete a última leitura válida por até duas amostras e, se a falha continuar, assume que não há alvo.

**Limites e ruído.** Leituras acima de 100 cm são limitadas a esse valor (10% das leituras de desenvolvimento), porque além desse ponto a mão está fora da zona de interação. Uma mediana móvel de três leituras remove picos isolados e uma média exponencial (alfa 0,65) suaviza o tremor restante.

**Janelas e rótulos.** Uma janela recebe o rótulo dominante, e só é mantida se ele cobrir pelo menos 60% das leituras; 6,5% das janelas possíveis são descartadas por serem transições ambíguas.

**Codificação e normalização.** O infravermelho booleano entra como fração da janela e as classes são codificadas por índice. Regressão logística, KNN e MLP usam padronização (média zero e desvio um) dentro de um pipeline ajustado só no treino de cada fold; modelos de árvore usam os atributos originais. Modelos que aceitam pesos de classe usam pesos balanceados.

A divisão é sempre por participante. No holdout, 7 participantes ficam para treino, 3 para validação e 2 para teste. A validação cruzada usa StratifiedGroupKFold com cinco folds, que mantém cada participante inteiro em um fold e equilibra a proporção das classes [Roberts et al. 2017]. Também executamos LeaveOneGroupOut, com dez folds, um por participante de desenvolvimento. O Leave-One-Out por janela não se aplica a este problema: janelas consecutivas compartilham 8 das 10 leituras e têm autocorrelação de 0,61 a 0,89 em todos os atributos, de modo que o modelo seria avaliado em cópias quase exatas do que viu no treino. O teste reservado não participa da análise exploratória, da busca de hiperparâmetros nem da escolha do modelo.

## 4. Modelos e otimização de hiperparâmetros

O baseline é uma regressão logística multinomial sobre os onze atributos padronizados. A escolha tem três motivos: é o modelo aprendido mais simples que usa os mesmos atributos dos demais; mede o quanto do problema é linear, o que dá sentido à comparação com modelos mais complexos; e ocupa cerca de 280 bytes na ESP32, pela estimativa do projeto. Um conjunto de regras fixas de domínio, sem treino, serve de referência adicional. Comparamos cinco famílias: árvore de decisão, Random Forest [Breiman 2001], AdaBoost com árvores de profundidade 1 [Freund e Schapire 1997], KNN [Cover e Hart 1967] e uma MLP compacta, todas em scikit-learn [Pedregosa et al. 2011].

Os hiperparâmetros foram escolhidos por Grid Search em cada família, com a mesma validação cruzada agrupada do desenvolvimento e o F1-macro médio como critério; em empate, vence a menor diferença entre treino e validação. Preferimos a busca em grade à aleatória e ao Optuna porque os espaços são pequenos o bastante para serem percorridos por inteiro, o que torna o resultado determinístico e fácil de auditar. Os espaços são pequenos de propósito: o pipeline roda no Airflow com uma CPU e o modelo escolhido precisa caber na ESP32. A Tabela 2 lista os valores avaliados, 73 combinações no total, com a configuração escolhida em negrito.

**Tabela 2. Grid Search: valores avaliados por modelo (escolhido em negrito), combinações e F1-macro médio do escolhido na validação agrupada**

| Modelo | Valores avaliados | Combinações | F1 |
|:---|:---|:---:|:---:|
| Regressão logística | C: 0,01; 0,1; 1; 10; **100**; 1000 | 6 | 0,977 |
| Árvore de decisão | profundidade: 3; 5; 7; **9** · mín. por folha: **1**; 3; 5 | 12 | 0,898 |
| Random Forest | árvores: 25; 50; **100** · profundidade: 4; 6; **8** · mín. por folha: **1**; 2; 4 | 27 | 0,932 |
| KNN | k: **3**; 5; 7; 11; 15 · pesos: uniforme; **distância** | 10 | 0,917 |
| AdaBoost | estimadores: 25; **50**; 100 · taxa: 0,1; 0,5; **1** | 9 | 0,629 |
| MLP | camadas: 16; 16×8; **32×16** · alfa: 0,0001; 0,001; **0,01** | 9 | 0,982 |

Escolher hiperparâmetros na mesma validação cruzada que mede o desempenho deixa a medida otimista [Cawley e Talbot 2010; Varma e Simon 2006]. Não usamos validação aninhada; por isso o teste reservado, que nunca entrou nas escolhas, é a estimativa final.

## 5. Resultados e análise crítica

A Tabela 3 reúne, para cada modelo, o F1-macro de treino e de validação nos cinco folds, o F1 no LeaveOneGroupOut, o desempenho no teste reservado, a taxa de falsos acionamentos em NEUTRAL e a memória estimada do modelo na ESP32. O desvio é entre folds, não um intervalo de confiança.

**Tabela 3. F1-macro na validação agrupada e no teste reservado (320 janelas de dois participantes), falsos acionamentos em NEUTRAL e memória estimada**

| Modelo | Treino | Validação<br>(5 folds) | LOGO<br>(10 folds) | Teste | Falsos<br>acion. | Memória |
|:---|:---:|:---:|:---:|:---:|:---:|---:|
| Regressão logística (baseline) | 0,994 | 0,977 ± 0,010 | 0,981 ± 0,010 | 0,953 | 0,0% | 0,3 kB |
| Regras (referência) | 0,531 | 0,530 ± 0,014 | 0,529 ± 0,024 | 0,546 | 10,2% | 0,5 kB |
| Árvore de decisão | 0,976 | 0,898 ± 0,034 | 0,895 ± 0,050 | 0,909 | 3,0% | 3,0 kB |
| Random Forest | 0,979 | 0,932 ± 0,031 | 0,933 ± 0,043 | 0,953 | 1,8% | 241,6 kB |
| KNN | 1,000 | 0,917 ± 0,027 | 0,921 ± 0,034 | 0,882 | 2,4% | 50,8 kB |
| AdaBoost | 0,660 | 0,629 ± 0,024 | 0,642 ± 0,050 | 0,766 | 9,0% | 1,0 kB |
| MLP | 0,999 | 0,982 ± 0,016 | 0,983 ± 0,018 | 0,970 | 0,0% | 4,0 kB |

**Sobreajuste e subajuste.** A Figura 6 permite ler o ajuste de cada modelo. As regras ficam em 0,53 no treino e na validação: falta capacidade, o que caracteriza subajuste. O AdaBoost com árvores de profundidade 1 também fica limitado (0,63): passar de 50 para 100 estimadores não muda o resultado. Árvore de decisão, KNN e Random Forest têm diferença entre treino e validação de 0,047 a 0,083, abaixo do limiar de 0,10 que adotamos para sobreajuste: ajustam melhor o treino, mas a validação continua alta. No KNN com pesos por distância, o F1 de treino igual a 1 é esperado, pois cada exemplo é vizinho de si mesmo. Regressão logística e MLP têm as menores diferenças (0,017 e 0,018) entre os modelos fortes.

![Treino e validação](figuras-am/06_ajuste.png)

**Figura 6. F1-macro de treino e de validação por modelo, com o desvio entre os cinco folds; à direita, o F1 de validação e a diferença entre treino e validação**

**Estabilidade e generalização.** A Figura 7 mostra o quanto o resultado depende de quem ficou de fora. Regressão logística e MLP são os mais estáveis: no pior participante ficam em 0,96 e 0,95. Árvore, Random Forest e KNN espalham mais (desvios de 0,034 a 0,050), e as duas primeiras têm participantes abaixo de 0,85. As médias do LeaveOneGroupOut ficam a 0,013 ou menos das médias dos cinco folds em todos os modelos, sinal de que as estimativas não dependem do esquema de validação. No teste reservado, MLP, árvore, Random Forest, KNN e regras ficam a menos de 1,3 desvio da média da validação. A regressão logística cai um pouco mais (0,953 contra 0,977 ± 0,010) e o AdaBoost sobe (0,766 contra 0,629 ± 0,024); com só dois participantes no teste, oscilações desse tamanho são esperadas e reforçam que a comparação entre modelos deve se apoiar nos folds, e não em um único teste.

![Estabilidade](figuras-am/07_estabilidade.png)

**Figura 7. F1-macro de cada modelo em cada participante deixado de fora (LeaveOneGroupOut): um ponto por fold e a média**

**Comparação estatística.** Para verificar se as diferenças vão além da variação entre folds, aplicamos o teste de Friedman aos dez folds do LeaveOneGroupOut e, em seguida, o teste de Wilcoxon pareado entre o melhor modelo e cada outro, com correção de Holm [Demšar 2006; Holm 1979]. O Friedman rejeita a igualdade dos modelos (estatística 56,68; p < 0,0001). A Tabela 4 mostra as comparações.

**Tabela 4. Comparação pareada com a MLP nos dez folds do LeaveOneGroupOut (Wilcoxon com correção de Holm, nível de 5%)**

| Modelo | Posto<br>médio | Diferença média<br>de F1 | p | p<br>corrigido | Diferença<br>significativa |
|:---|:---:|:---:|:---:|:---:|:---:|
| MLP | 1,30 | — | — | — | — |
| Regressão logística (baseline) | 1,75 | 0,003 | 0,625 | 0,625 | não |
| Random Forest | 3,25 | 0,050 | 0,002 | 0,012 | sim |
| KNN | 4,00 | 0,063 | 0,002 | 0,012 | sim |
| Árvore de decisão | 4,70 | 0,089 | 0,002 | 0,012 | sim |
| AdaBoost | 6,00 | 0,341 | 0,002 | 0,012 | sim |
| Regras (referência) | 7,00 | 0,455 | 0,002 | 0,012 | sim |

A MLP tem o melhor posto médio, mas **não é significativamente melhor que o baseline**: a diferença média de F1 é de 0,003 e o teste não a distingue do acaso (p = 0,625). Os dois superam todos os demais modelos. O valor de 0,002 se repete porque, com dez folds, é o menor p que o teste de Wilcoxon bilateral pode produzir. Os folds compartilham dados de treino, então o teste indica tendência e não independência estrita.

**Teste reservado.** Nas 320 janelas dos dois participantes nunca vistos (Figura 8), a MLP obteve F1-macro de 0,970 e acurácia de 97,8%, sem falsos acionamentos em NEUTRAL. A regressão logística obteve 0,953 e 96,9%, também sem falsos acionamentos. Nos dois modelos os erros se concentram entre RETREAT e HOLD: a MLP confundiu 5 janelas entre essas classes e a regressão logística, 9. É coerente com o fim de um afastamento lento, em que a distância quase não varia. Quando as janelas são agrupadas em episódios de gesto, a regressão logística reconheceu os 24 episódios do teste sem falsos acionamentos, e a MLP reconheceu 23 com um falso acionamento. As regras confundem principalmente HOLD com APPROACH, o que explica seu F1 baixo.

![Matrizes de confusão](figuras-am/08_matrizes.png)

**Figura 8. Matrizes de confusão no teste, do maior para o menor F1-macro**

**O que o resultado significa.** Um modelo linear sobre os onze atributos resolve o problema quase tão bem quanto a rede. Isso mostra que, no dataset simulado, o mérito está nos atributos, e que a tarefa é fácil: os saltos entre trechos (Seção 2) deixam nas janelas uma assinatura que uma combinação linear já captura. Com dados reais, em que a mão percorre o caminho entre as posições, essa vantagem deve diminuir e a comparação precisa ser refeita.

**Modelo publicado.** O seletor do modelo embarcado escolhe pela validação, sem consultar o teste, entre as famílias que o exportador para C++ cobre (árvore, Random Forest e MLP), e escolheu a MLP. A exportação estimou 4.264 bytes de flash (parâmetros mais código de inferência) e 352 bytes de pilha; a execução nativa do código C++ reproduziu as classes do Python nas 320 janelas do teste, com diferença máxima de probabilidade de 0,0000006. Diante do empate estatístico, a regressão logística, cerca de 14 vezes menor (Tabela 3), é a candidata natural para a placa; exportá-la é o primeiro trabalho futuro. Latência e memória na própria ESP32 ainda não foram medidas.

## 6. Arquitetura, MLOps e reprodutibilidade

A Figura 9 resume o caminho dos dados na solução, do dispositivo ao dashboard.

**Aquisição e MQTT.** O firmware da ESP32 publica as leituras por Wi-Fi e MQTT com TLS. Na stack Docker (Figura 9), um dispositivo simulado substitui a placa: publica uma leitura por mensagem, com QoS 1, a cada 70 ms, no mesmo tópico e contrato do firmware, sem parar. Sessões rotuladas para o treino chegam por outro tópico.

![Arquitetura](figuras-am/09_arquitetura.png)

**Figura 9. Caminho dos dados na solução: aquisição, MQTT, armazenamento, pipeline, rastreamento, API e dashboard**

**Recepção e armazenamento.** Um consumidor valida cada mensagem contra o contrato, rejeita duplicatas e só confirma o recebimento ao broker depois de gravar no PostgreSQL. As leituras do dispositivo ficam em uma tabela e as sessões rotuladas em outras duas, com o hash SHA-256 de cada sessão; a leitura posterior confere esse hash. Se o banco ficar fora do ar por instantes, o consumidor espera e o broker guarda as mensagens; no ensaio de falha, nenhuma leitura se perdeu.

**Pipeline no Airflow.** Um DAG com seis tarefas roda na subida da stack e depois a cada 15 minutos: configuração; ingestão, que lê do banco as sessões recebidas, junta com o dataset bootstrap e grava um snapshot imutável identificado pelo hash do conteúdo; preparação, que valida, filtra e gera o arquivo de janelas e atributos; verificação de dados novos, que encerra a execução quando nada mudou desde o último treino; treino, com Grid Search, validação agrupada e teste; e publicação do modelo validado.

**Rastreamento no MLflow.** Cada execução registra três experimentos [Zaharia et al. 2018]: baselines, comparação dos modelos (parâmetros, métricas, artefatos e modelo salvo) e Grid Search, uma execução por combinação. O modelo escolhido vai para o Model Registry, e a versão que serve a API recebe o alias de produção.

**Integração e API.** A API de inferência carrega o modelo publicado e passa a classificar, sem intervenção, tudo o que chega: cada janela de cada sessão nova e as leituras do dispositivo ao vivo. Para as sessões rotuladas ela compara a previsão com o rótulo e separa o acerto nas sessões que o modelo não usou no treino do acerto nas que usou, que é otimista.

**Dashboard.** O dashboard MotionLab consome a API e tem quatro níveis no painel Motion Intelligence: sinais ao vivo; modelos e experimentos, com métricas, matriz de confusão e as combinações do Grid Search; inferências, com a linha do tempo de cada sessão; e operação (Figura 10), que acompanha em tempo de execução os serviços, as leituras que chegam por MQTT e passam pelo banco, os indicadores e o caminho dos dados até o modelo em produção. Na execução da figura, o modelo publicado acertou 97,5% das 79 janelas de uma sessão que não participou do treino.

![Dashboard](figuras-am/painel_operacao.png)

**Figura 10. Dashboard MotionLab, nível Operação, durante a execução da stack com o dispositivo simulado: leituras recebidas por MQTT com a classe prevista em cada janela, serviços e indicadores**

**Docker e verificação.** Toda a solução sobe com um único comando, *docker compose up --build*: broker, dispositivo simulado, consumidor, PostgreSQL, Airflow, MLflow, API e dashboard. Um verificador automático percorre 26 conferências de ponta a ponta, entre elas o registro no MLflow, a deduplicação de mensagens, a inferência em dados novos, a gravação no banco e a recuperação depois de derrubar, um por vez, o consumidor, o broker, a API, o MLflow e o banco de dados.

O experimento deste relatório é o 20261201T043111_071657c0, executado a partir do commit dfcf2d1 do repositório, sem alterações locais, sobre o dataset de hash 38ad556d. Manifesto, avaliação, notebooks executados e o código que gera as figuras, as tabelas e este documento estão no repositório [Grupo 5 2026].

## 7. Limitações e trabalhos futuros

Todos os dados são simulados. O simulador troca de gesto com saltos instantâneos, tem pouca variação entre participantes e faz do infravermelho uma função exata da distância. Os resultados mostram que a tarefa é fácil para o simulador; não mostram que o sistema funciona assim com pessoas. Janelas sobrepostas reduzem a independência das observações, dois participantes de teste são poucos e a busca de hiperparâmetros não usa validação aninhada.

O próximo passo é coletar sessões com participantes reais, seguindo o guia de coleta do projeto, reservando os participantes de teste antes de explorar os dados e avaliando a coorte real separadamente da simulada. As métricas prioritárias nessa etapa são o F1 em HOLD e RETREAT, os falsos acionamentos em períodos longos sem gesto e a latência medida na ESP32. Ficam também para essa etapa a exportação da regressão logística para o firmware, a redução dos atributos de direção redundantes e a validação aninhada.

## 8. Conclusão

O MotionLab integra aquisição por sistema embarcado, MQTT, PostgreSQL, Airflow, MLflow, API, dashboard e Docker em um pipeline reprodutível, que retreina e publica o modelo quando chegam dados novos. Com validação agrupada por participante, Grid Search e teste estatístico, a MLP e o baseline de regressão logística empatam no topo e superam os demais modelos no dataset simulado; a MLP roda em C++ com o mesmo resultado do Python. A validação com usuários reais é a etapa que falta para sustentar o uso físico.

## Referências

- Breiman, L. (2001). Random forests. *Machine Learning*, 45(1):5–32.
- Cawley, G. C. e Talbot, N. L. C. (2010). On over-fitting in model selection and subsequent selection bias in performance evaluation. *Journal of Machine Learning Research*, 11:2079–2107.
- Cover, T. e Hart, P. (1967). Nearest neighbor pattern classification. *IEEE Transactions on Information Theory*, 13(1):21–27.
- Demšar, J. (2006). Statistical comparisons of classifiers over multiple data sets. *Journal of Machine Learning Research*, 7:1–30.
- Freund, Y. e Schapire, R. E. (1997). A decision-theoretic generalization of on-line learning and an application to boosting. *Journal of Computer and System Sciences*, 55(1):119–139.
- Grupo 5 (2026). MotionLab: repositório ChickenLittle. https://github.com/jhrvo0/ChickenLittle.
- Holm, S. (1979). A simple sequentially rejective multiple test procedure. *Scandinavian Journal of Statistics*, 6(2):65–70.
- Pedregosa, F. et al. (2011). Scikit-learn: machine learning in Python. *Journal of Machine Learning Research*, 12:2825–2830.
- Roberts, D. R. et al. (2017). Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure. *Ecography*, 40(8):913–929.
- Varma, S. e Simon, R. (2006). Bias in error estimation when using cross-validation for model selection. *BMC Bioinformatics*, 7:91.
- Zaharia, M. et al. (2018). Accelerating the machine learning lifecycle with MLflow. *IEEE Data Engineering Bulletin*, 41(4):39–45.
