# loterias-fetcher

[![CI](https://github.com/Quantilica/loterias-fetcher/actions/workflows/test.yml/badge.svg)](https://github.com/Quantilica/loterias-fetcher/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)

Coletor e conversor Lake Hive para dados abertos de **Loterias da Caixa Econômica Federal** (`loterias`), parte do ecossistema [Quantilica](https://quantilica.com).

## Instalação

### Via CLI Quantilica (recomendado)

```bash
quantilica install loterias
```

Para instalar com suporte à conversão Parquet Lake:

```bash
quantilica install loterias --extra analysis
```

### Como biblioteca Python

```bash
uv add loterias-fetcher --index https://index.quantilica.com/simple/
```

Com o extra de análise analítica:

```bash
uv add 'loterias-fetcher[analysis]' --index https://index.quantilica.com/simple/
```

## Uso via CLI

```bash
# Listar conjuntos disponíveis
quantilica loterias list

# Verificar novos arquivos e frescor
quantilica loterias check

# Sincronizar arquivos para o diretório local bruto
quantilica loterias sync -o /data/loterias

# Converter acervo bruto para o Universal Hive Parquet Lake
quantilica loterias convert -i /data/loterias --lake /data/lake
```

## Parquet tipado e contrato de colunas

O Parquet do lake é **tipado** e tem nomes descritivos em português. `data_sorteio` vira `date`, os valores em reais (`valor_arrecadacao_total`, `valor_acumulado`, `valor_estimativa_premio`, `valor_premio`) viram `decimal(18,2)` exato, as contagens (`concurso`, `faixa`, `posicao`, `quantidade_ganhadores`) viram `int32` e `acumulou` é lógica; `dezenas` continua texto. A partição `modalidade` fica no caminho, não dentro do Parquet.

Cada dataset (`concursos`, `rateio`, `ganhadores_municipio`) tem um contrato de colunas, um arquivo `contratos/<dataset_id>.columns.toml` empacotado com o fetcher. Ele é a fonte única de nomes e tipos: diz o nome da coluna no lake, o nome na fonte, o tipo, o formato da data, a descrição e a unidade, que alimentam a documentação. O conversor lê a planilha XLSX e o JSON de detalhe como antes e aplica o contrato por `loterias_fetcher.lake.contrato(dataset_id)`; o rodapé do arquivo registra `quantilica.schema_version`, `quantilica.contract.version` e a contagem de valores que viraram nulo por falha de conversão (`quantilica.cast_nulls`).

- Uma coluna que o contrato não declara **faz a conversão do arquivo falhar**, com o nome da coluna na mensagem: declare-a no contrato (e suba `contract_version`) antes de reconverter.
- Um valor que não converte para o tipo derruba o arquivo quando passa de 0,1% das linhas; abaixo disso vira nulo e é contado no rodapé. Uma data fora do formato `dd/mm/aaaa` é falha de conversão; a data vazia é nula.
- `dezenas` vazia (Loteria Federal e Loteca, que não têm colunas de bolas) agora é nula, e não texto vazio.
- Mudar a versão do contrato (`contract_version`) faz o próximo `convert` reconverter os arquivos, sem `--force`.

## Planilha regerada sem sorteio novo

A Caixa regera o XLSX de cada modalidade todo dia e grava dentro dele um carimbo de atualização (o elemento `AtualizadoPeloTimerJobEm`, nos `customXml/item*.xml` do ZIP). A planilha só muda quando há sorteio novo, mas o carimbo muda sempre, e com ele o `sha256` do arquivo. Por isso o `sync` compara o arquivo baixado com a versão vigente pelos membros do ZIP (nome, tamanho e sha256 do conteúdo descomprimido), ignorando só o texto desse elemento:

- **Mesmos membros:** o arquivo novo é descartado, a versão vigente continua e o sidecar dela registra a conferência em `verified_at` (`sha256` e `fetched_at` não mudam). O resumo do `sync` conta a entrada como pulada (`regerado-sem-mudanca`).
- **Algum membro diferente** (planilha com sorteio novo, membro novo ou removido): a versão nova é gravada ao lado da anterior.
- **Sem como comparar** (versão vigente sem o arquivo no disco ou sem sidecar legível, XLSX ilegível ou incompleto): a versão nova é gravada, como antes. Na dúvida, nada é descartado.

As versões já gravadas não são alteradas.

## Documentação dos dados

O que cada dataset contém, de onde vem, como chega ao lake e os cuidados de uso: [docs/README.md](docs/README.md).

## Licença

Distribuído sob licença MIT. Consulte [LICENSE](LICENSE) para mais detalhes.
