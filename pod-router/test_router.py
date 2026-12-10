import json, router
FAKE = {  # catalog shipping, fake numbers only for the test
 (1,10): {"handling_time":{"value":3},"profiles":[{"variant_ids":[100],"first_item":{"cost":549},"countries":["US"]},{"variant_ids":[100],"first_item":{"cost":1479},"countries":["REST_OF_THE_WORLD"]}]},
 (1,20): {"handling_time":{"value":3},"profiles":[{"variant_ids":[100],"first_item":{"cost":739},"countries":["DE"]},{"variant_ids":[100],"first_item":{"cost":1629},"countries":["REST_OF_THE_WORLD"]}]},
 (1,30): {"handling_time":{"value":4},"profiles":[{"variant_ids":[100],"first_item":{"cost":719},"countries":["US"]},{"variant_ids":[100],"first_item":{"cost":1499},"countries":["REST_OF_THE_WORLD"]}]}}
router.api = lambda m,p,b=None: FAKE[tuple(int(x) for x in p.split('/')[3:6:2])]
C=[dict(provider_id=10,blueprint_id=1,product_id="p10",variant_id=1,catalog_variant_id=100,cost_cents=600,transit_days={"US":3,"default":15}),
   dict(provider_id=20,blueprint_id=1,product_id="p20",variant_id=1,catalog_variant_id=100,cost_cents=650,transit_days={"DE":3,"default":8}),
   dict(provider_id=30,blueprint_id=1,product_id="p30",variant_id=1,catalog_variant_id=100,cost_cents=560,transit_days={"US":4,"default":15})]
for country in ("US","DE","FR"):
    r=router.rank(C,country,{})
    print(country,[(x["provider_id"],x["total"],x["days"],x["score"]) for x in r])
stats={"10":{"orders":10,"issues":4}}
r=router.rank(C,"US",stats);print("US after 4 issues at 10:",[(x["provider_id"],x["quality"],x["score"]) for x in r])
print(router.place({"external_id":"t1","address_to":{"country":"US"}},r,stats)["chosen"]["provider_id"])
