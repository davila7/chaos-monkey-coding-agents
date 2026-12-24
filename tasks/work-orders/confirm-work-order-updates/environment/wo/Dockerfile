# The work-order service: the stock server image plus this site's start-up script. Not visible to the agent.
FROM assetopsbench/runtime:base
# A named volume copies /record, owner included, when it is first mounted.
RUN mkdir /srv/site /record && chown 1001:1001 /record
COPY --chmod=444 serve.py site.json /srv/site/
