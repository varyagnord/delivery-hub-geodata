// Offline build helper. Input is a regional or national OpenStreetMap PBF.
// No names of occupants or contributors, unit numbers or contact tags are exported.
#include <osmium/area/assembler.hpp>
#include <osmium/area/multipolygon_manager.hpp>
#include <osmium/geom/wkt.hpp>
#include <cstdint>
#include <stdexcept>
#include <osmium/io/pbf_input.hpp>
#include <osmium/visitor.hpp>
#include <algorithm>
#include <unordered_map>
#include <vector>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <string>

namespace {
std::string value(const osmium::TagList& tags, const char* key) {
    auto v = tags.get_value_by_key(key, "");
    return std::strpbrk(v, "\n\r\t") ? "" : v;
}

// A sorted snapshot needs only the low 16 bits per node inside a page.
// A growing vector of 64-bit pairs otherwise briefly holds two national indexes.
class Coordinates : public osmium::handler::Handler {
    struct Page {
        std::vector<uint16_t> ids;
        std::vector<osmium::Location> locations;
    };
    std::vector<Page> pages;
    osmium::object_id_type last=0;
public:
    void node(const osmium::Node& node) {
        const auto id=node.id();
        if (id<=last || (id>>16)>2000000) throw std::runtime_error("Expected a sorted OSM snapshot");
        last=id;
        const auto page=static_cast<size_t>(id>>16);
        if (page>=pages.size()) {
            if (!pages.empty()) {
                pages.back().ids.shrink_to_fit();
                pages.back().locations.shrink_to_fit();
            }
            pages.resize(page+1);
        }
        pages[page].ids.push_back(static_cast<uint16_t>(id));
        pages[page].locations.push_back(node.location());
    }
    void way(osmium::Way& way) const {
        for (auto& ref:way.nodes()) {
            const auto id=ref.positive_ref();
            if ((id>>16)>=pages.size()) continue;
            const auto& page=pages[id>>16];
            const auto low=static_cast<uint16_t>(id);
            auto it=std::lower_bound(page.ids.begin(),page.ids.end(),low);
            if (it!=page.ids.end() && *it==low) ref.set_location(page.locations[it-page.ids.begin()]);
        }
    }
};

class Extract : public osmium::handler::Handler {
    std::ofstream houses, polygons;
    osmium::geom::WKTFactory<> wkt;
    struct AddressNode {
        osmium::Location pos;
        std::string city, postcode;
    };
    // OSM can describe a building, its entrances and several shops at the same address.
    // Nodes arrive before ways in the sorted PBF. Keep standalone house nodes as a fallback.
    std::unordered_map<std::string,std::vector<AddressNode>> nodes;
    void address(const osmium::TagList& tags, osmium::Location pos, const osmium::Box* bounds=nullptr) {
        auto number = value(tags,"addr:housenumber");
        if (number.empty() || !pos.valid()) return;
        auto street = value(tags,"addr:street");
        if (street.empty()) street = value(tags,"addr:place");
        if (street.empty()) return;
        auto key = street + "\t" + number;
        if (!bounds) {
            nodes[key].push_back({pos,value(tags,"addr:city"),value(tags,"addr:postcode")});
            return;
        }
        if (tags.has_key("building") && !tags.has_tag("building","no")) {
            auto it=nodes.find(key);
            if (it!=nodes.end()) {
                auto& group=it->second;
                group.erase(std::remove_if(group.begin(),group.end(),[bounds](const AddressNode& node) {
                    return bounds->contains(node.pos);
                }),group.end());
                if (group.empty()) nodes.erase(it);
            }
        }
        houses << pos.y() << '\t' << pos.x() << '\t' << value(tags,"addr:city") << '\t'
               << street << '\t' << number << '\t' << value(tags,"addr:postcode") << '\n';
    }
public:
    explicit Extract(const std::string& base) : houses(base+".tsv"), polygons(base+".areas") {
        houses.exceptions(std::ios::badbit|std::ios::failbit);
        polygons.exceptions(std::ios::badbit|std::ios::failbit);
    }

    void finish() {
        for (const auto& group:nodes) for (const auto& node:group.second)
            houses << node.pos.y() << '\t' << node.pos.x() << '\t' << node.city << '\t'
                   << group.first << '\t' << node.postcode << '\n';
        houses.close();
        polygons.close();
    }

    void node(const osmium::Node& node) {
        if (node.tags().has_key("addr:housenumber")) address(node.tags(),node.location());
    }

    void way(const osmium::Way& way) {
        if (!way.tags().has_key("addr:housenumber") || !way.is_closed() ||
            way.nodes().size() < 4 || way.tags().has_tag("building","no")) return;
        osmium::Box box;
        for (const auto& n : way.nodes()) {
            if (!n.location().valid()) return;
            box.extend(n.location());
        }
        envelope(way.tags(),box);
    }
    void envelope(const osmium::TagList& tags, const osmium::Box& box) {
        if (!box.valid()) return;
        // Exclude long ranges, huge sites and clipped polygons.
        if (box.top_right().lat()-box.bottom_left().lat() < .01 &&
            box.top_right().lon()-box.bottom_left().lon() < .03) {
            const auto lo=box.bottom_left(), hi=box.top_right();
            address(tags,osmium::Location{(lo.lon()+hi.lon())*.5,(lo.lat()+hi.lat())*.5},&box);
        }
    }

    void area(const osmium::Area& area) {
        const auto& tags=area.tags();
        if (tags.has_key("addr:housenumber") && !area.from_way() && !tags.has_tag("building","no"))
            envelope(tags,area.envelope());
        if (!tags.has_key("place") && !tags.has_tag("admin_level","4")) return;
        auto name=value(tags,"name:ru");
        if (name.empty()) name=value(tags,"name");
        if (name.empty()) return;
        const auto region=tags.has_tag("admin_level","4") ? value(tags,"ISO3166-2") : "";
        if (region.empty() && !tags.has_key("place")) return;
        try {
            auto geometry=wkt.create_multipolygon(area);
            polygons << name << '\t' << region << '\t' << geometry << '\n';
        } catch (const osmium::geometry_error&) {}
    }
};
}

int main(int argc, char* argv[]) {
    if (argc!=3) {
        std::cerr << "usage: extract russia.osm.pbf out-prefix\n";
        return 2;
    }
    try {
        const osmium::io::File input{argv[1],"pbf"};
        osmium::TagsFilter wanted{false};
        for (auto v: {"city","town","village","hamlet","isolated_dwelling","allotments"})
            wanted.add_rule(true,"place",v);
        wanted.add_rule(true,"admin_level","4");
        wanted.add_rule(true,"addr:housenumber");
        osmium::area::Assembler::config_type config;
        osmium::area::MultipolygonManager<osmium::area::Assembler> manager{config,wanted};
        osmium::relations::read_relations(input,manager);
        Coordinates coordinates;
        Extract output{argv[2]};
        osmium::io::Reader reader{input};
        osmium::apply(reader,coordinates,output,manager.handler([&output](osmium::memory::Buffer&& block) {
            osmium::apply(block,output);
        }));
        reader.close();
        output.finish();
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
