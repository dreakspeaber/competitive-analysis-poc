// URL list: one item per page to fetch.
const { companies } = $input.first().json;
return companies.flatMap((c) => c.urls.map((url) => ({ json: { company_index: c.index, url } })));
