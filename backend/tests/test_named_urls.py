"""The page addresses a person wrote, and the one spelling a fetch is compared in."""

import pytest

from app.agents.named_urls import addresses_named_in, page_address

pytestmark = pytest.mark.security


class TestOneSpelling:
    def test_scheme_host_default_port_trailing_slash_and_fragment_do_not_make_a_new_page(
        self,
    ) -> None:
        assert page_address("HTTPS://Example.COM.:443/pricing/#faq") == (
            "https://example.com/pricing"
        )
        assert page_address("http://example.com:80") == "http://example.com/"

    def test_the_query_and_a_port_of_its_own_are_part_of_the_page(self) -> None:
        assert page_address("https://example.com:8443/a?b=1") == "https://example.com:8443/a?b=1"
        assert page_address("https://example.com/a?") == "https://example.com/a"

    def test_a_path_is_percent_encoded_one_way(self) -> None:
        assert page_address("https://example.com/a b") == page_address("https://example.com/a%20b")
        assert page_address("https://example.com/é") == page_address("https://example.com/%C3%A9")

    def test_malformed_escapes_stay_the_bytes_they_name(self) -> None:
        assert page_address("https://example.com/%FF") == "https://example.com/%FF"
        assert page_address("https://example.com/%FF") != page_address("https://example.com/%FE")

    def test_an_internationalized_host_is_compared_as_it_goes_out(self) -> None:
        assert page_address("https://bücher.example/") == "https://xn--bcher-kva.example/"
        assert page_address("http://[::1]:8080/a") == "http://[::1]:8080/a"

    @pytest.mark.parametrize(
        "url",
        [
            "ftp://example.com/",
            "https://",
            "https://example.com:port/",
            "https://user:pw@example.com/",
            "https://straße.example/",
            "https://ﬀ.example/",
            f"https://{'a' * 64}.example/",
        ],
    )
    def test_an_address_that_names_no_page_is_never_matched(self, url: str) -> None:
        assert page_address(url) is None


class TestALookAlikeIsAnotherPage:
    @pytest.mark.parametrize(
        "fetched",
        [
            "https://\u0440\u0430\u0443\u0440\u0430l.com/",
            "https://paypal.com.evil.example/",
            "https://www.paypal.com/",
            "https://pay.paypal.com/",
            "http://paypal.com/",
        ],
    )
    def test_only_the_same_address_matches(self, fetched: str) -> None:
        assert page_address(fetched) not in addresses_named_in("check paypal.com")


class TestWhatTextNames:
    def test_a_url_counts_as_written_and_a_bare_domain_names_its_root(self) -> None:
        named = addresses_named_in("read example.com and https://Example.com/pricing/")

        assert named == {"https://example.com/", "https://example.com/pricing"}

    def test_a_domain_with_a_port_and_a_path_keeps_both(self) -> None:
        assert addresses_named_in("go to example.com:8443/a?b=1#c, then") == {
            "https://example.com:8443/a?b=1"
        }

    def test_an_email_address_a_version_and_an_abbreviation_name_no_page(self) -> None:
        assert addresses_named_in("mail bob@example.com about v1.2, e.g. today") == frozenset()

    def test_the_sentence_around_a_url_is_not_part_of_it(self) -> None:
        named = addresses_named_in(
            "see (https://en.wikipedia.org/wiki/Foo_(bar)). Or <https://x.example/a>, "
            "or [docs](https://x.example/a/b)!"
        )

        assert named == {
            "https://en.wikipedia.org/wiki/Foo_(bar)",
            "https://x.example/a",
            "https://x.example/a/b",
        }

    def test_an_address_that_names_no_page_is_left_out(self) -> None:
        assert addresses_named_in("https://user@example.com/ and straße.example") == frozenset()

    def test_a_host_another_scheme_names_is_not_read_as_a_bare_domain(self) -> None:
        assert addresses_named_in("ftp://example.com/file") == frozenset()
