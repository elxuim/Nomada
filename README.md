# Nomada

**Uma base de conhecimento offline, leve, para Linux.** Wikipédia, guias de sobrevivência e medicina, mapa de Portugal com pesquisa, biblioteca de PDFs/ebooks e cursos, tudo acessível no navegador **sem internet**.

Inspirado no [Project NOMAD](https://github.com/Crosstalk-Solutions/project-nomad), mas sem IA, sem Docker, sem base de dados e sem nada que arranque sozinho. Corre num portátil normal.

| | Nomada | Project NOMAD |
|---|---|---|
| Instalação | um script, tudo dentro de uma pasta | Docker + MySQL + vários contentores |
| Memória sem cursos | ~80 MB | < 1 GB (muito mais com IA) |
| IA | não | sim (Ollama, recomenda GPU) |
| Arranque | só quando tu mandas | serviço permanente |

## O que tem

- **Enciclopédias e guias** ([Kiwix](https://kiwix.org)): Wikipédia PT completa, Wikilivros, Wikcionário, Gutenberg PT, iFixit PT, e em inglês o essencial para emergências: WikiMed, manuais de primeiros socorros, pós-catástrofe, água potável, conservação de alimentos e nós.
- **Mapa de Portugal** (continente, Madeira e Açores) até ao nível da rua, com **pesquisa offline de ~180 000 locais**: localidades, hospitais, farmácias, bombeiros, fontes, postos de combustível… Ao pesquisar no mapa, aparecem primeiro os mais próximos.
- **Biblioteca**: os teus PDFs, EPUBs e documentos, com pesquisa **dentro do texto** e um leitor de EPUB no navegador.
- **Cursos**: Khan Academy em português de Portugal (Matemática, Ciências), através do [Kolibri](https://learningequality.org/kolibri/). Opcional.
- **Guia rápido de emergência** em português: números úteis, água e kit de 72 horas.
- **Pesquisa única** que procura em tudo ao mesmo tempo.
- Funciona no **telemóvel** de qualquer pessoa ligada à mesma rede de casa. Tem modo escuro.

## Instalação

Funciona em **Debian, Ubuntu, Mint e Fedora** (e derivados). Precisa de internet só nesta fase.

```bash
git clone https://github.com/elxuim/Nomada.git
cd Nomada
./instalar.sh
```

O instalador:
- pede `sudo` **apenas** para instalar pacotes que faltem (`python3`, `curl`, `poppler-utils`) e pergunta antes;
- descarrega o `kiwix-serve` oficial para a pasta `bin/`;
- guarda localmente as bibliotecas e os tipos de letra do mapa (nada vem da internet depois);
- pergunta se queres o Kolibri (cursos).

## Descarregar conteúdos

```bash
./descarregar.sh
```

Aparece um menu com tamanhos. Escreve os números que queres, ou `r` para a seleção recomendada (~27 GB com a Wikipédia completa). Outras formas:

```bash
./descarregar.sh recomendado
```

```bash
./descarregar.sh 3 9 16
```

```bash
./descarregar.sh atualizar
```

- Se um download for interrompido, corre o mesmo comando outra vez e ele **retoma** de onde parou.
- Cada ficheiro é **verificado** (SHA-256) antes de ser usado.
- O mapa de Portugal (~700 MB) é recortado diretamente do mapa-mundo da [Protomaps](https://protomaps.com), descarregando só a parte de Portugal (cerca de 1 minuto numa boa ligação).

## Usar

```bash
./nomada.sh iniciar
```

Abre **http://localhost:8080**. Os outros aparelhos da rede usam o endereço que o comando mostra (ex.: `http://192.168.1.20:8080`).

```bash
./nomada.sh parar
```

```bash
./nomada.sh estado
```

### Biblioteca

Copia PDFs, EPUBs e outros documentos para `dados/biblioteca/` (podes criar subpastas). Para pesquisar dentro do texto:

```bash
./nomada.sh indexar
```

Só lê ficheiros novos ou alterados, por isso podes repetir sempre que juntares documentos.

## Configuração

Copia `nomada.conf.exemplo` para `nomada.conf` para mudar:
- **a pasta dos dados** (por exemplo, um disco externo: `DADOS=/media/eu/Disco/nomada`);
- as portas;
- `REDE_LOCAL=nao` para só este computador ter acesso.

### Fedora: abrir as portas para a rede de casa

O Fedora bloqueia por omissão as ligações de outros aparelhos:

```bash
sudo firewall-cmd --permanent --add-port=8080/tcp --add-port=8090/tcp --add-port=8091-8092/tcp
```

```bash
sudo firewall-cmd --reload
```

## Portas

| Porta | Serviço |
|---|---|
| 8080 | Painel (página principal) |
| 8090 | Enciclopédias (kiwix-serve) |
| 8091, 8092 | Cursos (Kolibri) |

## Organização

```
instalar.sh        instalação
descarregar.sh     menu de conteúdos
nomada.sh          iniciar / parar / estado / indexar
painel/            servidor web (Python, sem dependências) e páginas
ferramentas/       recorte do mapa, índice de locais, indexação, downloads
dados/             conteúdos descarregados (não vão para o git)
```

## Notas

- Não há autenticação: qualquer pessoa na tua rede local pode consultar. Não exponhas o Nomada à internet.
- Na primeira vez que abres os Cursos, o Kolibri pede uma configuração rápida (idioma, nome, utilizador).
- Dados do mapa © colaboradores do [OpenStreetMap](https://www.openstreetmap.org/copyright), via Protomaps. Conteúdos Kiwix: licenças dos respetivos projetos (Wikimedia: CC BY-SA).
