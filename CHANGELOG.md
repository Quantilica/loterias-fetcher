# Changelog

Todas as alterações notáveis neste projeto serão documentadas neste arquivo.

O formato é baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/),
e este projeto adere ao [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [0.6.1] - 2026-12-28

### Removido

- Módulo interno `loterias_fetcher._catalog_base` (`DatasetEntry`, `GroupInfo`, `static_dataset` e `annual_datasets`), sem uso pelo pacote. O catálogo de datasets continua vindo de `loterias_fetcher.catalog` (`GROUPS`, `GROUP_ALIASES` e `list_datasets`).

## [0.6.0] - 2026-12-27

### Adicionado

- Teste da política de frescor declarada e do carimbo do nome do bruto.
- **Contrato de colunas por dataset** (`src/loterias_fetcher/contratos/<dataset_id>.columns.toml`, empacotado com o fetcher e lido por `loterias_fetcher.lake.contrato()`): nome final, nome na fonte, tipo, formato, descrição e unidade de cada coluna de `concursos`, `rateio` e `ganhadores_municipio`. A tabela Variáveis das páginas em `docs/datasets/` passa a derivar dele.

### Corrigido

- **O `sync` não grava mais uma versão nova do XLSX quando só o carimbo diário mudou.** A Caixa regera o XLSX de cada modalidade todo dia e grava um carimbo de atualização (`AtualizadoPeloTimerJobEm`, em `customXml/item*.xml`); a planilha só muda com sorteio novo, mas o `sha256` mudava todo dia, então cada dia gravava uma versão do bruto sem dado novo e o lake reconvertia à toa (e, num dia sem sorteio em nenhuma modalidade, a conversão acusava Parquets reescritos sem manifesto novo). Agora o arquivo baixado é comparado com a versão vigente pelos membros do ZIP (nome, tamanho e sha256 do conteúdo descomprimido), ignorando apenas o texto desse elemento: sendo os mesmos, o arquivo novo é descartado, a vigente continua e o sidecar dela ganha `verified_at` (sem mudar `sha256` nem `fetched_at`), e a entrada aparece como pulada (`regerado-sem-mudanca`) no resumo. Membro diferente (planilha com sorteio novo, membro novo ou removido), versão vigente sem o arquivo no disco ou sem sidecar legível e XLSX ilegível ou incompleto gravam a versão nova, como antes. Novo módulo `loterias_fetcher.regeneracao`. As versões já gravadas não são alteradas.

### Alterado

- **A casca do fetcher passa a vir do `quantilica-core`.** `cli.py` usa `load_host_app`/`standalone_main`, o `convert` do plugin vem de `lazy_lake_convert`, `contrato()` e a mensagem de erro em uma linha usam `load_packaged_contract` e `one_line` do `quantilica-analytics`, e os quatro testes de molde (identidade, CLI autônoma, `convert` sem o extra e documentação) viram uma classe de `quantilica.core.testing`. Nenhum comportamento muda; a CLI autônoma deixa de alterar `sys.argv`. Os pisos sobem para `quantilica-core>=0.40.0` (dependência base e grupo `dev`) e `quantilica-analytics>=0.25.0` (extra `analysis`), as primeiras versões publicadas com o kit.
- **BREAKING (para quem lê o lake): o Parquet passa a ser tipado e os nomes de várias colunas mudam** (`contract_version` 2, `quantilica.schema_version` 2). `data_sorteio` vira `date` (era texto `dd/mm/aaaa`), os valores em reais viram `decimal(18,2)` (eram `double`) e os inteiros viram `int32` (eram `int64`). Renomeadas: `arrecadacao_total` → `valor_arrecadacao_total`, `estimativa_premio` → `valor_estimativa_premio`, `acumulado` → `acumulou` (em `concursos`); `ganhadores` → `quantidade_ganhadores` (em `rateio` e `ganhadores_municipio`); `municipio` → `nome_municipio` e `uf` → `sigla_uf` (em `ganhadores_municipio`). `concurso`, `dezenas`, `valor_acumulado`, `faixa`, `descricao_faixa`, `valor_premio` e `posicao` mantêm o nome. Um lake gerado por versões anteriores precisa ser reconstruído (`convert --force` não basta: misturaria colunas antigas e novas).
- `dezenas` vazia (Loteria Federal e Loteca) passa de texto vazio a nulo, e `valor_acumulado`, que o conversor nunca preenche, deixa de ter o tipo `null` e passa a `decimal(18,2)` nulo.
- Uma data de sorteio fora do formato `dd/mm/aaaa`, ou um prêmio com mais de duas casas decimais, passa a ser falha de conversão (derruba o arquivo acima de 0,1% das linhas; abaixo disso vira nulo e é contado em `quantilica.cast_nulls`).
- O extra `analysis` passa a depender de um `quantilica-analytics` (e de um `quantilica-core`) com contrato de colunas tipado (`DataContract.from_toml`, `SCHEMA_VERSION`); os pisos são `quantilica-core>=0.40.0` e `quantilica-analytics>=0.25.0`.
- A mensagem de erro de conversão de um arquivo passa a ficar em uma linha, com a coluna que falhou e os exemplos do motor.

## [0.5.0] - 2026-12-06

### Adicionado

- O sidecar de cada arquivo passa a registrar `source_meta.modified_source = "coleta"`: a API da Caixa não manda `Last-Modified` nem `ETag`, e assim a ausência de data deixa de parecer "não sabemos". Vale para o `sync` (exige um `quantilica-cli` com `FetcherApp.default_modified_source`; com um mais antigo o atributo é ignorado) e para os downloads diretos do cliente, que passam `modified_source="coleta"` e por isso pedem `quantilica-core>=0.29.0`.

### Alterado

- Piso de `quantilica-core` (dependência base e extra `docs`) sobe para 0.29.0, que aceita `modified_source` em `download_with_manifest`.

## [0.4.1] - 2026-12-01

### Alterado

- **Conversão do detalhe mais rápida.** A conversão de `rateio` e `ganhadores_municipio` agora abre uma única conexão DuckDB por dataset (`LakeWriter.session()` do `quantilica-analytics` 0.16.0), em vez de uma por concurso gravado. O resultado no lake é o mesmo; a economia é de 10 a 35 ms por membro. O piso de `quantilica-analytics` sobe para 0.16.0.

## [0.4.0] - 2026-11-28

### Corrigido

- **Conversor do lake não grava mais dado errado sem erro.** Antes, planilha sem a coluna `Concurso` usava a primeira coluna no lugar; sem colunas de bolas gravava `dezenas` vazio; linha com número de concurso ilegível sumia sem registro; e prêmio ou número de ganhadores ausentes no JSON viravam zero. Agora: planilha sem a coluna do concurso (`Concurso` ou, na Loteria Federal, `Extração`) ou, fora da Federal e da Loteca, sem colunas de bolas é erro do arquivo (a mensagem lista as colunas encontradas, nada é gravado e a conversão sai com erro); linhas com número ilegível são contadas num aviso e, acima de 1% das linhas, o arquivo inteiro é erro; campo ausente no JSON de detalhe (`faixa`, `descricaoFaixa`, `numeroDeGanhadores`, `valorPremio`, `municipio`, `uf`, `ganhadores`) vira nulo, e zero só quando a fonte informa zero. O esquema do Parquet não muda (as colunas já aceitavam nulo).
- **Conversor com entrada ausente é erro.** Diretório de entrada inexistente, ou `concursos`/`detalhe` ausente quando o dataset foi pedido por nome (ou quando faltam os dois), devolvia resultado vazio sem erro; agora entra em `errors`. Arquivo de modalidade desconhecida é ignorado com aviso.
- **Manifestos laterais do acervo (`*.json.manifest.json`) são ignorados na descoberta do detalhe**, sem aviso de modalidade desconhecida.
- **Piso de dependência:** o plugin importa `quantilica.cli.summary` (contadores do resumo), que existe a partir do `quantilica-cli` 0.27.0; o grupo de desenvolvimento passa a exigir `quantilica-cli>=0.27.0` (o `quantilica-cli` é o host do plugin e não é dependência de execução do pacote).
- **Número vazio no JSON de detalhe vira nulo.** `faixa`, `numeroDeGanhadores`, `valorPremio` e `ganhadores` com texto vazio ou só espaços derrubavam o JSON inteiro (`int('')`); agora são nulos, como a ausência.
- **O host lido do `params.txt` é validado.** Só vale `https` em host de `.caixa.gov.br`, sem usuário, porta ou consulta, e com o mesmo caminho base do host fixo (`/portaldeloterias`); qualquer outro valor (caminho extra, outro domínio, `javascript:`, endereço malformado) é descartado com aviso e vale o fixo, sem exceção. Entrada que falha no host resolvido, quando ele difere do fixo, é tentada uma vez pelo host fixo antes de contar como erro; a diferença é registrada uma vez por execução.
- **`sync` usa o host que a Caixa publica.** O catálogo gravava o host fixo em todas as URLs e só o `backfill` tentava resolvê-lo, e mesmo ali a leitura do `params.txt` nunca funcionava (passava `timeout` ao `get`, que não o aceita, e caía sempre no host fixo). Agora a leitura funciona, o `sync` (e o `--from-plan`) resolve o host uma vez por execução e o fixo fica como reserva, com aviso quando a leitura falha ou a resposta não traz o endereço. Um host novo entra na política de tráfego.
- **`--summary-json` do `sync` traz os contadores.** O download próprio do plugin não preenchia `last_download_stats`; agora `downloaded`, `skipped`, `bytes_downloaded` e `failed` saem com valores.
- **`backfill`:** o JSON baixado é validado (uma página HTML com `200` não vira mais um `.json`); as funções `download_contest` e `download_xlsx` passam `source_id`, `dataset_id` e `producer` ao core (antes a chamada real terminava em `TypeError`); um único cliente por execução (o `params.txt` é lido uma vez, não por concurso); e a modalidade cujo último concurso não veio deixa de ser ignorada com aviso: vira a unidade `<modalidade>:ultimo`, que falha, entra no checkpoint e faz o comando sair com erro.

## [0.3.2] - 2026-11-24

### Corrigido

- **Detalhe do concurso sem linhas num dataset grava o membro vazio.** O detalhe de cada modalidade é um arquivo só (o concurso mais recente) e a versão nova substitui a anterior. Quando o concurso não teve ganhador por município (`listaMunicipioUFGanhadores` vazia), o conversor não gravava o membro de `ganhadores_municipio` e o grupo ficava com o da versão anterior, cuja origem já não era a vigente (`origem_superada` na auditoria, em `duplasena`, `megasena` e `supersete`). O membro agora vai vazio, com o esquema, e tira do grupo as linhas da versão anterior. Vale também para `rateio`. Como consequência, toda modalidade passa a ter o Parquet agrupado dos dois datasets, mesmo sem linhas.

### Alterado
- CI e infraestrutura alinhados ao template (fetcher-template v0.2.1).
- Sem `DATA_DIR`, o diretório de dados deixa de ser `~/data` e passa a ser `$XDG_DATA_HOME/quantilica` (ou `~/.local/share/quantilica`). Quem define `DATA_DIR` não muda de caminho.

## [0.3.1] - 2026-11-15
### Adicionado
- Testes: identidade do registro conferida.
- Testes com servidor falso que recusa com `429` (com e sem `Retry-After`): as 22 entradas do catálogo terminam, as requisições simultâneas e o espaçamento respeitam a política e o `429` pausa o host inteiro.

### Alterado
- Requer `quantilica-core>=0.23.0` (política por host com token bucket e pausa no `429`).
- Política de tráfego da API da Caixa (`host_policy`): uma requisição a cada 2 s por host, sem rajada, no máximo 2 simultâneas e, num `429`, pausa do host inteiro pelo `Retry-After` do servidor ou, sem ele, por 10 s dobrando a cada `429` seguido.

### Corrigido
- A coleta (`sync`/`pipeline`) deixa de falhar com `HTTP 429` em algumas modalidades: o download da CLI usava um cliente por thread, sem a política por host, e a API recebia as requisições em paralelo. Agora todas as threads compartilham um único cliente com a política, e o número de threads respeita o `max_concurrency` do host.
- CI: o pyproject declara o PyPI antes do índice Quantilica (`[[tool.uv.index]]`), e o workflow perde `--index` e `--index-strategy`. Com a estratégia padrão `first-index`, o `uv sync` só consulta o índice para o que não está no PyPI (`quantilica-analytics`) e deixa de receber o 503 intermitente que o GitHub Pages devolve a caminhos inexistentes.

## [0.3.0] - 2026-11-14

### Adicionado
- O fetcher declara os fatos da fonte (`FetcherInfo`: id canônico, apelidos, órgão, licença, página e cadência) para o registro de fetchers da Quantilica.

### Alterado
- Requer `quantilica-core>=0.19.0` (e `quantilica-cli>=0.17.0` como host).
- `FetcherInfo.licenca` passa a declarar a licença da fonte: Sem licença declarada; dados públicos pela Lei 12.527/2011 (LAI) e Decreto 8.777/2016.

## [0.2.3] - 2026-11-09

### Adicionado
- Documentação dos dados em `docs/`, conforme a norma de documentação dos dados: página, dicionário de todas as variáveis e esquema de referência para cada um dos três datasets. Um teste a verifica.

### Corrigido
- A Lotomania saía sem nenhuma linha na conversão para o lake. A planilha da Caixa não traz o atributo `r` (referência da célula) e, ao reler o arquivo como texto, todas as células iam para a primeira coluna. Agora, sem `r`, a coluna é a posição da célula na linha. Exige reconversão da Lotomania para recuperar os concursos. As demais modalidades não mudam.

## [0.2.2] - 2026-11-06

### Corrigido
- O `backfill` e a leitura do endereço da API deixam de engolir erros: modalidade que falha ao obter o último concurso e falha ao ler o `params.txt` (que cai no host padrão) agora são registradas em `warning`.

### Alterado
- A chave do arquivo bruto no lake passa a ser montada com `composite_file_key` do `quantilica-core` (nome do arquivo e, quando houver, o membro do ZIP), sem mudar as partições.

## [0.2.1] - 2026-11-04

### Corrigido
- `lake`: XLSX que o leitor padrão (calamine) rejeita, por exemplo com célula numérica malformada (`Parse float error: invalid float literal`), é relido como texto, sem descartar linhas; valores em formato brasileiro (`1.234,56`) seguem a regra de conversão existente e células vazias viram nulo.

## [0.2.0] - 2026-11-04

### Corrigido
- Lake: `rateio` e `ganhadores_municipio` gravam cada concurso como membro do arquivo
  agrupado `<modalidade>.parquet` (`LakeWriter.write_member`). Antes, a modalidade
  inteira era escrita com o primeiro JSON como origem: reconverter após um concurso novo
  era pulado por sha256 e as linhas dos demais concursos se perdiam.
- Lake: `converted` não conta mais escritas puladas (`skipped` separado). JSON ilegível
  ou sem número de concurso vira erro contado, não arquivo vazio.
- Sem o extra `analysis`, o comando `convert` termina com código 1 e a instrução de instalação (`quantilica install loterias --extra analysis`), sem traceback.

### Alterado
- O nome-base dos arquivos brutos vem de `file_key` do `quantilica-core`, com resultado idêntico no lake.

## [0.1.0] - 2026-11-01

### Adicionado
- Versão inicial do pacote `loterias-fetcher` (`quantilica loterias`).
- Suporte a `list`, `check`, `sync` e verificação de frescor via SDK `FetcherApp`.

- Conversor Universal Hive Parquet Lake com `DatasetSpec` em `lake.py`.

